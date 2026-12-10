"""GEDCOM 5.5.1: leitura (para um plano de importação) e exportação."""

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .dates import FlexDate, make_iso
from .importing import ImportPlan, PlanEvent, PlanFamily, PlanPerson, PlanSource
from .models import Event, Family, Person, Source

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_LINE = re.compile(r"^\s*(\d+)\s+(?:(@[^@\s]+@)\s+)?(\S+)(?:\s(.*))?$")

PERSON_TAGS = {
    "BIRT": "birth", "CHR": "baptism", "BAPM": "baptism", "CONF": "confirmation", "DEAT": "death",
    "BURI": "burial", "CREM": "burial", "RESI": "residence", "OCCU": "occupation", "EDUC": "education",
    "RELI": "religion", "NATI": "nationality", "EMIG": "migration", "IMMI": "migration",
}
ATTRIBUTE_TAGS = {"OCCU", "EDUC", "RELI", "NATI", "RESI"}  # o valor é a descrição
OTHER_PERSON_TAGS = {
    "CENS": "Censo", "GRAD": "Graduação", "RETI": "Reforma", "WILL": "Testamento",
    "PROB": "Inventário", "NATU": "Naturalização", "TITL": "Título",
}
FAMILY_TAGS = {"MARR": "marriage", "ENGA": "engagement", "DIV": "divorce"}
# Etiquetas sem interesse para a aplicação: não geram aviso
NOISE_TAGS = {
    "CHAN", "_UID", "RIN", "RFN", "AFN", "REFN", "UID", "_UPD", "_TYPE", "_FREL", "_MREL", "SUBM", "ADDR",
    "PHON", "EMAIL", "FAX", "WWW", "_PRIVATE", "RESN", "ALIA", "ASSO", "SUBN", "SLGC", "SLGS", "ANCI", "DESI",
}


class GedcomError(ValueError):
    pass


@dataclass
class Node:
    level: int
    tag: str
    value: str = ""
    xref: str = ""
    children: list["Node"] = field(default_factory=list)

    def first(self, tag: str) -> "Node | None":
        return next((c for c in self.children if c.tag == tag), None)

    def all(self, tag: str) -> list["Node"]:
        return [c for c in self.children if c.tag == tag]

    def text(self, tag: str) -> str:
        child = self.first(tag)
        return child.value.strip() if child else ""


def decode(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    head = data[:2000].decode("latin-1", "replace")
    match = re.search(r"^\s*1\s+CHAR\s+(\S+)", head, re.MULTILINE | re.IGNORECASE)
    charset = match.group(1).upper() if match else "UTF-8"
    if charset == "ANSEL":
        raise GedcomError(
            "O ficheiro usa a codificação ANSEL, que não é suportada. Exporte-o de novo como UTF-8."
        )
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def parse(text: str) -> tuple[list[Node], list[str]]:
    """Lê o texto GEDCOM numa lista de registos de nível 0. Junta CONC/CONT ao valor do registo pai."""
    roots: list[Node] = []
    stack: list[Node] = []
    problems = 0
    for raw in text.splitlines():
        if not raw.strip():
            continue
        match = _LINE.match(raw.lstrip("\ufeff"))
        if not match:
            problems += 1
            continue
        level, xref, tag, value = int(match[1]), match[2] or "", match[3].upper(), match[4] or ""
        if tag in ("CONC", "CONT") and stack:
            parent = stack[-1]
            parent.value += value if tag == "CONC" else "\n" + value
            continue
        node = Node(level, tag, value, xref)
        while stack and stack[-1].level >= level:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        elif level == 0:
            roots.append(node)
        else:
            problems += 1
            continue
        stack.append(node)
    warnings = [f"{problems} linha(s) do ficheiro não eram válidas e foram ignoradas."] if problems else []
    return roots, warnings


# --- Datas -------------------------------------------------------------------------------------


def _single(text: str) -> str:
    match = re.fullmatch(r"(?:(\d{1,2})\s+)?(?:([A-Z]{3})\s+)?(\d{1,4})(?:/\d{1,4})?(?:\s+B\.?C\.?)?", text.strip())
    if not match:
        raise ValueError(text)
    day, month, year = match.groups()
    if month and month not in MONTHS:
        raise ValueError(text)
    if day and not month:
        raise ValueError(text)
    return make_iso(int(year), MONTHS.index(month) + 1 if month else None, int(day) if day else None)


def parse_date(text: str) -> FlexDate | None:
    """Data GEDCOM -> data da aplicação. Levanta ValueError se não for reconhecida."""
    value = " ".join(text.upper().split())
    if not value:
        return None
    if value.startswith("("):
        raise ValueError(text)
    if match := re.fullmatch(r"(?:BET|FROM)\s+(.+?)\s+(?:AND|TO)\s+(.+)", value):
        first, second = _single(match[1]), _single(match[2])
        if first > second:
            raise ValueError(text)
        return FlexDate("between", first, second)
    for prefix, qual in (("ABT", "about"), ("CAL", "about"), ("EST", "about"), ("BEF", "before"),
                         ("TO", "before"), ("AFT", "after"), ("FROM", "after")):
        if value.startswith(prefix + " "):
            return FlexDate(qual, _single(value[len(prefix) + 1:]))
    return FlexDate(None, _single(value))


def _part(iso: str) -> str:
    pieces = iso.split("-")
    if len(pieces) == 1:
        return str(int(pieces[0]))
    month = MONTHS[int(pieces[1]) - 1]
    if len(pieces) == 2:
        return f"{month} {int(pieces[0])}"
    return f"{int(pieces[2])} {month} {int(pieces[0])}"


def format_date(qual: str | None, d1: str, d2: str | None = None) -> str:
    if qual == "between" and d2:
        return f"BET {_part(d1)} AND {_part(d2)}"
    prefix = {"about": "ABT ", "before": "BEF ", "after": "AFT "}.get(qual or "", "")
    return prefix + _part(d1)


# --- Importação --------------------------------------------------------------------------------


def _clean_name(value: str) -> tuple[str, str]:
    """'Maria José /Silva/ Jr.' -> ('Maria José Jr.', 'Silva')"""
    match = re.match(r"^(.*?)/(.*?)/(.*)$", value)
    if not match:
        return value.strip(), ""
    given = " ".join(f"{match[1]} {match[3]}".split())
    return given, match[2].strip()


def _notes(node: Node, notes: dict[str, str]) -> str:
    texts = []
    for child in node.all("NOTE"):
        value = child.value.strip()
        texts.append(notes.get(value, "") if value.startswith("@") else value)
    return "\n".join(t for t in texts if t)


def _event(
    node: Node, kind: str, tag: str, notes: dict[str, str], warnings: list[str], who: str,
    source_titles: dict[str, str],
) -> PlanEvent:
    extra_notes = [_notes(node, notes)] if node.all("NOTE") else []
    date = None
    raw_date = node.text("DATE")
    if raw_date:
        try:
            date = parse_date(raw_date)
        except ValueError:
            warnings.append(f"{who}: data não reconhecida «{raw_date}» (guardada nas notas do evento).")
            extra_notes.append(f"Data original: {raw_date}")
    description = ""
    if tag in ATTRIBUTE_TAGS:
        description = node.value.strip()
    elif tag == "DEAT":
        description = node.text("CAUS")
    elif tag == "EVEN":
        if kind in ("military", "separation"):
            description = node.value.strip()
        else:
            description = node.text("TYPE") or node.value.strip()
    elif tag in OTHER_PERSON_TAGS:
        description = " ".join(x for x in (OTHER_PERSON_TAGS[tag], node.value.strip()) if x)
    source_ref, detail = "", ""
    for citation in node.all("SOUR"):
        value = citation.value.strip()
        if value.startswith("@") and not source_ref:
            source_ref, detail = value, citation.text("PAGE")
        elif value.startswith("@"):
            extra = source_titles.get(value, value)
            page = citation.text("PAGE")
            extra_notes.append(f"Fonte adicional: {extra}{', ' + page if page else ''}")
        elif value:
            extra_notes.append(f"Fonte: {value}")
    return PlanEvent(
        type=kind,
        date=date,
        place=node.text("PLAC"),
        description=description,
        notes="\n".join(n for n in extra_notes if n),
        source_ref=source_ref,
        source_detail=detail,
    )


def _event_kind_for_even(node: Node, family: bool) -> str:
    label = (node.text("TYPE") or node.value).strip().lower()
    if family and label in {"separation", "separação", "separacao"}:
        return "separation"
    if not family and label in {"military service", "serviço militar", "servico militar"}:
        return "military"
    return "other"


def read_gedcom(data: bytes) -> ImportPlan:
    roots, warnings = parse(decode(data))
    plan = ImportPlan(warnings=warnings)
    notes = {n.xref: n.value.strip() for n in roots if n.tag == "NOTE" and n.xref}
    ignored: dict[str, int] = {}

    def note_ignored(node: Node) -> None:
        if node.tag not in NOISE_TAGS:
            ignored[node.tag] = ignored.get(node.tag, 0) + 1

    for node in roots:
        if node.tag == "SOUR" and node.xref:
            plan.sources[node.xref] = PlanSource(
                ref=node.xref,
                title=node.text("TITL") or node.text("ABBR"),
                author=node.text("AUTH"),
                details=" · ".join(x for x in (node.text("PUBL"), node.text("TEXT")) if x),
                url=node.text("_URL") or node.text("WWW"),
                notes=_notes(node, notes),
            )

    child_relations: dict[tuple[str, str], str] = {}
    titles = {ref: source.title for ref, source in plan.sources.items()}
    for node in roots:
        if node.tag != "INDI" or not node.xref:
            continue
        person = PlanPerson(ref=node.xref, notes=_notes(node, notes))
        names = node.all("NAME")
        for position, name in enumerate(names):
            given, surname = _clean_name(name.value)
            given = name.text("GIVN") or given
            surname = name.text("SURN") or surname
            kind = name.text("TYPE").lower()
            if position == 0:
                person.given_names, person.surname = given, surname
                person.nickname = name.text("NICK")
            elif kind in ("birth", "maiden") and surname:
                person.birth_surname = surname
        if not person.nickname:
            person.nickname = node.text("NICK")
        person.sex = {"M": "M", "F": "F"}.get(node.text("SEX").upper()[:1], "U")
        who = person.full_name or node.xref
        for child in node.children:
            tag = child.tag
            if tag in PERSON_TAGS:
                person.events.append(_event(child, PERSON_TAGS[tag], tag, notes, plan.warnings, who, titles))
            elif tag in OTHER_PERSON_TAGS:
                person.events.append(_event(child, "other", tag, notes, plan.warnings, who, titles))
            elif tag == "EVEN":
                kind = _event_kind_for_even(child, family=False)
                person.events.append(_event(child, kind, tag, notes, plan.warnings, who, titles))
            elif tag == "FAMC":
                child_relations[(node.xref, child.value.strip())] = {
                    "ADOPTED": "adopted", "FOSTER": "foster"
                }.get(child.text("PEDI").upper(), "biological")
            elif tag == "_LIVING":
                person.life_status = "living"
            elif tag not in ("NAME", "SEX", "NICK", "NOTE", "FAMS"):
                note_ignored(child)
        if any(c.tag == "DEAT" for c in node.children):
            person.life_status = "deceased"
        plan.people[node.xref] = person

    for node in roots:
        if node.tag != "FAM":
            continue
        partners = [node.text("HUSB"), node.text("WIFE")]
        family = PlanFamily(partners=[p for p in partners if p in plan.people])
        for child in node.children:
            tag = child.tag
            if tag in FAMILY_TAGS:
                if tag == "MARR":
                    family.union_type = "married"
                family.events.append(
                    _event(child, FAMILY_TAGS[tag], tag, notes, plan.warnings, "Família", titles)
                )
            elif tag == "EVEN":
                kind = _event_kind_for_even(child, family=True)
                family.events.append(_event(child, kind, tag, notes, plan.warnings, "Família", titles))
            elif tag == "CHIL" and child.value.strip() in plan.people:
                ref = child.value.strip()
                family.children.append((ref, child_relations.get((ref, node.xref), "biological")))
            elif tag == "_UNION" and child.value.strip().lower() == "partners" and family.union_type != "married":
                family.union_type = "partners"
            elif tag not in ("HUSB", "WIFE", "CHIL", "NOTE"):
                note_ignored(child)
        plan.families.append(family)

    if ignored:
        summary = ", ".join(f"{tag} ×{count}" for tag, count in sorted(ignored.items()))
        plan.warnings.append(f"Dados sem equivalente na aplicação foram ignorados: {summary}.")
    if not plan.people:
        raise GedcomError("O ficheiro não tem pessoas (registos INDI). Não parece ser um GEDCOM válido.")
    return plan


# --- Exportação --------------------------------------------------------------------------------

EXPORT_TAGS = {
    "birth": "BIRT", "baptism": "BAPM", "confirmation": "CONF", "death": "DEAT", "burial": "BURI",
    "residence": "RESI", "occupation": "OCCU", "education": "EDUC", "religion": "RELI",
    "nationality": "NATI", "migration": "EMIG",
}


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def line(self, level: int, tag: str, value: str = "", xref: str = "") -> None:
        head = f"{level} {xref} {tag}" if xref else f"{level} {tag}"
        self.lines.append(f"{head} {value}" if value != "" else head)

    def text(self, level: int, tag: str, value: str) -> None:
        """Valor com várias linhas e/ou comprido: usa CONT/CONC (máx. ~240 caracteres por linha)."""
        pieces = value.replace("\r", "").split("\n")
        for index, piece in enumerate(pieces):
            chunks = [piece[i : i + 240] for i in range(0, len(piece), 240)] or [""]
            for number, chunk in enumerate(chunks):
                if index == 0 and number == 0:
                    self.line(level, tag, chunk)
                else:
                    self.line(level + 1, "CONT" if number == 0 else "CONC", chunk)


def _write_event(w: _Writer, tag: str, event: Event, value: str = "", type_label: str = "") -> None:
    w.line(1, tag, value)
    if type_label:
        w.line(2, "TYPE", type_label)
    if event.date1:
        w.line(2, "DATE", format_date(event.date_qual, event.date1, event.date2))
    if event.place:
        w.text(2, "PLAC", event.place.name)
    if event.type == "death" and event.description:
        w.text(2, "CAUS", event.description)
    if event.notes:
        w.text(2, "NOTE", event.notes)
    if event.source_id:
        w.line(2, "SOUR", f"@S{event.source_id}@")
        if event.source_detail:
            w.text(3, "PAGE", event.source_detail)


def export_gedcom(db: Session, app_name: str = "Arvore Genealogica") -> str:
    people = db.scalars(
        select(Person)
        .options(selectinload(Person.events).selectinload(Event.place), selectinload(Person.child_links))
        .order_by(Person.id)
    ).all()
    families = db.scalars(
        select(Family)
        .options(
            selectinload(Family.children),
            selectinload(Family.events).selectinload(Event.place),
            selectinload(Family.partner1),
            selectinload(Family.partner2),
        )
        .order_by(Family.id)
    ).all()
    sources = db.scalars(select(Source).order_by(Source.id)).all()

    fams_of: dict[int, list[int]] = {}
    for family in families:
        for pid in (family.partner1_id, family.partner2_id):
            if pid is not None:
                fams_of.setdefault(pid, []).append(family.id)

    w = _Writer()
    w.line(0, "HEAD")
    w.line(1, "SOUR", app_name)
    w.line(1, "GEDC")
    w.line(2, "VERS", "5.5.1")
    w.line(2, "FORM", "LINEAGE-LINKED")
    w.line(1, "CHAR", "UTF-8")

    for person in people:
        w.line(0, "INDI", xref=f"@I{person.id}@")
        given, surname = person.given_names, person.surname
        w.line(1, "NAME", f"{given} /{surname}/".strip())
        if given:
            w.line(2, "GIVN", given)
        if surname:
            w.line(2, "SURN", surname)
        if person.nickname:
            w.line(2, "NICK", person.nickname)
        if person.birth_surname and person.birth_surname != surname:
            w.line(1, "NAME", f"{given} /{person.birth_surname}/".strip())
            w.line(2, "TYPE", "birth")
            w.line(2, "SURN", person.birth_surname)
        w.line(1, "SEX", person.sex)
        if person.life_status == "living":
            w.line(1, "_LIVING", "Y")
        has_death = False
        for event in sorted(person.events, key=lambda e: (e.sort_key is None, e.sort_key or 0, e.id)):
            if event.type == "death":
                has_death = True
            if event.type in EXPORT_TAGS:
                attribute = event.type in ("occupation", "education", "religion", "nationality", "residence")
                value = event.description if attribute else ""
                _write_event(w, EXPORT_TAGS[event.type], event, value)
            elif event.type == "military":
                _write_event(w, "EVEN", event, event.description, type_label="Military service")
            else:
                _write_event(w, "EVEN", event, "", type_label=event.description or "Other")
        if person.life_status == "deceased" and not has_death:
            w.line(1, "DEAT", "Y")
        for link in person.child_links:
            w.line(1, "FAMC", f"@F{link.family_id}@")
            if link.relation != "biological":
                w.line(2, "PEDI", link.relation)
        for family_id in fams_of.get(person.id, []):
            w.line(1, "FAMS", f"@F{family_id}@")
        if person.notes:
            w.text(1, "NOTE", person.notes)

    for family in families:
        w.line(0, "FAM", xref=f"@F{family.id}@")
        partners = [p for p in (family.partner1, family.partner2) if p is not None]
        husband = next((p for p in partners if p.sex == "M"), None)
        wife = next((p for p in partners if p.sex == "F" and p is not husband), None)
        rest = [p for p in partners if p is not husband and p is not wife]
        husband = husband or (rest.pop(0) if rest else None)
        wife = wife or (rest.pop(0) if rest else None)
        if husband:
            w.line(1, "HUSB", f"@I{husband.id}@")
        if wife:
            w.line(1, "WIFE", f"@I{wife.id}@")
        for link in sorted(family.children, key=lambda c: c.person_id):
            w.line(1, "CHIL", f"@I{link.person_id}@")
        has_marriage = False
        for event in sorted(family.events, key=lambda e: (e.sort_key is None, e.sort_key or 0, e.id)):
            tag = {"marriage": "MARR", "engagement": "ENGA", "divorce": "DIV"}.get(event.type)
            if tag == "MARR":
                has_marriage = True
            if tag:
                _write_event(w, tag, event)
            else:
                label = "Separation" if event.type == "separation" else (event.description or "Other")
                _write_event(w, "EVEN", event, "", type_label=label)
        if family.union_type == "married" and not has_marriage:
            w.line(1, "MARR", "Y")
        if family.union_type == "partners":
            w.line(1, "_UNION", "partners")  # etiqueta própria: o GEDCOM não distingue união de facto

    for source in sources:
        w.line(0, "SOUR", xref=f"@S{source.id}@")
        w.text(1, "TITL", source.title)
        if source.author:
            w.text(1, "AUTH", source.author)
        if source.details:
            w.text(1, "PUBL", source.details)
        if source.url:
            w.line(1, "_URL", source.url)
        if source.notes:
            w.text(1, "NOTE", source.notes)

    w.line(0, "TRLR")
    return "\n".join(w.lines) + "\n"
