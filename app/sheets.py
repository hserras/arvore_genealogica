"""Importação de folhas de Excel (.xlsx) e CSV: uma linha por pessoa, com relações por ID ou por nome."""

import csv
import io
import re
from datetime import date, datetime

from .dates import parse_date
from .importing import ImportPlan, PlanEvent, PlanFamily, PlanPerson
from .textutil import normalize_text

MAX_ROWS = 5000

# campo -> cabeçalhos aceites (comparados sem acentos, maiúsculas nem pontuação)
SYNONYMS: dict[str, tuple[str, ...]] = {
    "id": ("id", "codigo", "n", "no", "numero", "ref", "referencia", "identificador"),
    "full_name": ("nome completo", "full name", "nome e apelido", "nome apelido"),
    "given": ("nomes proprios", "nome proprio", "primeiro nome", "nome", "nomes", "given names", "given name",
              "first name", "first names"),
    "surname": ("apelido", "apelidos", "sobrenome", "ultimo nome", "surname", "last name", "family name"),
    "birth_surname": ("apelido de nascimento", "apelido de solteira", "nome de solteira", "birth surname",
                      "maiden name"),
    "nickname": ("alcunha", "alcunhas", "nickname"),
    "sex": ("sexo", "genero", "sex", "gender"),
    "status": ("estado", "vivo", "vivo falecido", "vivo ou falecido", "status", "living", "alive"),
    "birth_date": ("data de nascimento", "data nascimento", "nascimento", "nasc", "nascido", "born",
                   "birth date", "date of birth", "birth", "dn"),
    "birth_place": ("local de nascimento", "local nascimento", "naturalidade", "nascido em", "birth place",
                    "place of birth"),
    "death_date": ("data de falecimento", "data falecimento", "falecimento", "data de morte", "data morte",
                   "morte", "obito", "data de obito", "falecido em", "died", "death date", "date of death",
                   "death"),
    "death_place": ("local de falecimento", "local falecimento", "local de morte", "local do obito",
                    "death place", "place of death"),
    "death_cause": ("causa de morte", "causa de falecimento", "causa da morte", "cause of death",
                    "death cause"),
    "burial_date": ("data da sepultura", "data de sepultura", "sepultura", "data de funeral", "burial date",
                    "burial"),
    "burial_place": ("local da sepultura", "local de sepultura", "cemiterio", "burial place"),
    "occupation": ("profissao", "ocupacao", "emprego", "occupation", "job", "profession"),
    "father": ("id do pai", "id pai", "pai", "father", "father id"),
    "mother": ("id da mae", "id mae", "mae", "mother", "mother id"),
    "spouse": ("id do conjuge", "id conjuge", "conjuge", "marido mulher", "marido ou mulher", "esposo a",
               "esposo", "esposa", "companheiro a", "spouse", "partner", "husband wife"),
    "marriage_date": ("data de casamento", "data casamento", "casamento", "casou em", "marriage date",
                      "marriage", "married"),
    "marriage_place": ("local de casamento", "local casamento", "marriage place", "place of marriage"),
    "notes": ("notas", "nota", "observacoes", "obs", "comentarios", "notes", "comments"),
}
_LOOKUP = {name: field for field, names in SYNONYMS.items() for name in names}

TEMPLATE_HEADERS = [
    "ID", "Nomes próprios", "Apelido", "Apelido de nascimento", "Alcunha", "Sexo", "Estado",
    "Data de nascimento", "Local de nascimento", "Data de falecimento", "Local de falecimento",
    "Causa de morte", "Data da sepultura", "Local da sepultura", "Profissão", "Pai", "Mãe", "Cônjuge",
    "Data de casamento", "Local de casamento", "Notas",
]
_PARTICLES = {"de", "da", "do", "dos", "das", "e", "del", "di"}


class SheetError(ValueError):
    pass


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return (value.date() if isinstance(value, datetime) else value).isoformat()
    if isinstance(value, bool):
        return "sim" if value else "não"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _read_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise SheetError("Não consegui abrir o ficheiro Excel. Confirme que é um .xlsx válido.") from exc
    sheet = workbook.worksheets[0]
    rows = []
    for row in sheet.iter_rows(values_only=True):
        rows.append([_cell(v) for v in row])
        if len(rows) > MAX_ROWS + 1:
            raise SheetError(f"A folha tem demasiadas linhas (máximo {MAX_ROWS}).")
    return rows


def _read_csv(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")
    head = text.splitlines()[0] if text.strip() else ""
    delimiter = max((";", ",", "\t"), key=head.count)
    rows = []
    for row in csv.reader(io.StringIO(text), delimiter=delimiter):
        rows.append([cell.strip() for cell in row])
        if len(rows) > MAX_ROWS + 1:
            raise SheetError(f"A folha tem demasiadas linhas (máximo {MAX_ROWS}).")
    return rows


def _normalize_header(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalize_text(text)).split())


def split_name(text: str) -> tuple[str, str]:
    """Último nome = apelido (com partículas como «da»/«de»); o resto são os nomes próprios."""
    tokens = text.split()
    if len(tokens) < 2:
        return text.strip(), ""
    surname = [tokens[-1]]
    while len(tokens) > len(surname) + 1 and tokens[-len(surname) - 1].lower() in _PARTICLES:
        surname.insert(0, tokens[-len(surname) - 1])
    return " ".join(tokens[: len(tokens) - len(surname)]), " ".join(surname)


def _event_date(text: str, label: str, line: int, warnings: list[str]):
    """(data, nota). Aceita também DD.MM.AAAA e DD-MM-AAAA."""
    if not text:
        return None, ""
    value = text.strip()
    if match := re.fullmatch(r"(\d{1,2})[.\-](\d{1,2})[.\-](\d{4})", value):
        value = f"{match[1]}/{match[2]}/{match[3]}"
    try:
        return parse_date(value), ""
    except ValueError:
        warnings.append(f"Linha {line}: {label} não reconhecida «{text}» (guardada nas notas).")
        return None, f"{label} original: {text}"


def _sex(text: str) -> str:
    first = normalize_text(text)[:1]
    return "M" if first in ("m", "h") else "F" if first == "f" else "U"


def _status(text: str) -> str:
    value = normalize_text(text)
    if value in ("vivo", "viva", "living", "alive", "sim", "s", "yes", "y", "1", "true"):
        return "living"
    if value in ("falecido", "falecida", "morto", "morta", "deceased", "dead", "nao", "n", "no", "0", "false"):
        return "deceased"
    return "unknown"


def read_sheet(data: bytes, filename: str) -> ImportPlan:
    rows = _read_xlsx(data) if filename.lower().endswith(".xlsx") else _read_csv(data)
    header_index = next((i for i, r in enumerate(rows) if sum(1 for c in r if c) >= 2), None)
    if header_index is None:
        raise SheetError("A folha está vazia.")
    plan = ImportPlan()
    columns: dict[int, str] = {}
    unknown = []
    for index, title in enumerate(rows[header_index]):
        if not title:
            continue
        field = _LOOKUP.get(_normalize_header(title))
        if field and field not in columns.values():
            columns[index] = field
        else:
            unknown.append(title)
    fields = set(columns.values())
    if not fields & {"given", "surname", "full_name"}:
        raise SheetError(
            "Não encontrei nenhuma coluna de nome (por exemplo «Nome completo» ou «Nomes próprios» e «Apelido»). "
            "Use o modelo de Excel como ponto de partida."
        )
    if unknown:
        plan.warnings.append("Colunas não reconhecidas (ignoradas): " + ", ".join(unknown) + ".")

    records: list[tuple[int, dict[str, str]]] = []
    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        values = {field: row[i] if i < len(row) else "" for i, field in columns.items()}
        if any(values.values()):
            records.append((offset, values))

    people: dict[str, PlanPerson] = {}
    meta: dict[str, tuple[int, dict[str, str]]] = {}
    split_count = 0
    for line, values in records:
        given, surname = values.get("given", ""), values.get("surname", "")
        if values.get("full_name") and not (given or surname):
            given, surname = split_name(values["full_name"])
            split_count += 1
        if not (given or surname):
            plan.warnings.append(f"Linha {line}: sem nome, ignorada.")
            continue
        ref = values.get("id") or f"linha {line}"
        if ref in people:
            plan.warnings.append(f"Linha {line}: o ID «{ref}» repete-se; foi renomeado.")
            ref = f"{ref} (linha {line})"
        person = PlanPerson(
            ref=ref,
            given_names=given,
            surname=surname,
            birth_surname=values.get("birth_surname", ""),
            nickname=values.get("nickname", ""),
            sex=_sex(values.get("sex", "")),
            life_status=_status(values.get("status", "")),
            notes=values.get("notes", ""),
        )
        for kind, date_field, place_field, desc_field in (
            ("birth", "birth_date", "birth_place", None),
            ("death", "death_date", "death_place", "death_cause"),
            ("burial", "burial_date", "burial_place", None),
        ):
            when, note = _event_date(values.get(date_field, ""), "Data", line, plan.warnings)
            event = PlanEvent(
                type=kind,
                date=when,
                place=values.get(place_field, ""),
                description=values.get(desc_field, "") if desc_field else "",
                notes=note,
            )
            if not event.is_empty():
                person.events.append(event)
                if kind == "death":
                    person.life_status = "deceased"
        if values.get("occupation"):
            person.events.append(PlanEvent(type="occupation", description=values["occupation"]))
        people[ref] = person
        meta[ref] = (line, values)
    if split_count:
        plan.warnings.append(
            f"{split_count} nome(s) completo(s) foram divididos: o último nome fica como apelido. "
            "Pode corrigir depois na ficha de cada pessoa."
        )

    by_name: dict[str, list[str]] = {}
    for ref, person in people.items():
        by_name.setdefault(normalize_text(person.full_name), []).append(ref)
    by_id = {ref.lower(): ref for ref in people}
    stubs: dict[str, str] = {}

    def resolve(text: str, sex: str, label: str, line: int) -> str | None:
        text = text.strip()
        if not text:
            return None
        if text.lower() in by_id:
            return by_id[text.lower()]
        matches = by_name.get(normalize_text(text), [])
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            plan.warnings.append(f"Linha {line}: «{text}» ({label}) corresponde a várias pessoas; usei a primeira.")
            return matches[0]
        key = normalize_text(text)
        if key not in stubs:
            given, surname = split_name(text)
            ref = f"novo: {text}"
            people[ref] = PlanPerson(ref=ref, given_names=given, surname=surname, sex=sex)
            stubs[key] = ref
            plan.warnings.append(
                f"Linha {line}: «{text}» ({label}) não existe na folha; criei uma pessoa nova com esse nome."
            )
        return stubs[key]

    families: dict[frozenset[str], PlanFamily] = {}

    def family_of(partners: list[str]) -> PlanFamily:
        key = frozenset(partners)
        if key not in families:
            families[key] = PlanFamily(partners=partners)
        return families[key]

    for ref, (line, values) in meta.items():
        father = resolve(values.get("father", ""), "M", "pai", line)
        mother = resolve(values.get("mother", ""), "F", "mãe", line)
        parents = [p for p in (father, mother) if p and p != ref]
        if parents:
            family_of(parents).children.append((ref, "biological"))
        spouse = resolve(values.get("spouse", ""), "U", "cônjuge", line)
        if spouse and spouse != ref:
            family = family_of([ref, spouse])
            family.union_type = "married"
            when, note = _event_date(values.get("marriage_date", ""), "Data", line, plan.warnings)
            marriage = PlanEvent(
                type="marriage", date=when, place=values.get("marriage_place", ""), notes=note
            )
            if not marriage.is_empty() and not any(e.type == "marriage" for e in family.events):
                family.events.append(marriage)

    plan.people = people
    plan.families = list(families.values())
    if not plan.people:
        raise SheetError("Não encontrei nenhuma pessoa na folha.")
    return plan


def build_template() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Pessoas"
    sheet.append(TEMPLATE_HEADERS)
    sheet.append([1, "José Maria", "Conceição", "", "", "M", "falecido", "1890", "Lisboa, Portugal", "12/05/1965",
                  "Porto, Portugal", "", "", "", "Lavrador", "", "", "", "", "", ""])
    sheet.append([2, "Ana", "Ferreira", "", "", "F", "falecido", "c. 1895", "Faro, Portugal", "1970", "", "", "", "",
                  "Doméstica", "", "", 1, "03/06/1918", "Lisboa, Portugal", ""])
    sheet.append([3, "António", "Conceição", "", "Toni", "M", "vivo", "13/05/1920", "Lisboa, Portugal", "", "", "",
                  "", "", "Professor", 1, 2, "", "", "", "Exemplo: o pai e a mãe indicam-se pelo ID (ou pelo nome)"])
    for index in range(1, len(TEMPLATE_HEADERS) + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 22
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"

    help_sheet = workbook.create_sheet("Instruções")
    for line in (
        "Uma linha por pessoa. Apague as 3 linhas de exemplo e preencha as suas.",
        "Só é obrigatório o nome. A coluna ID é opcional, mas ajuda a ligar pais e cônjuges sem ambiguidade.",
        "Pai, Mãe e Cônjuge: escreva o ID da outra pessoa ou o nome tal como está na folha.",
        "Se escrever um nome que não existe na folha, a aplicação cria uma pessoa nova com esse nome.",
        "Sexo: M ou F. Estado: vivo, falecido ou deixe em branco.",
        "Datas: 1920, 05/1920, 13/05/1920, c. 1920, antes de 1920, depois de 1920, entre 1900 e 1910.",
        "Cônjuge e Data/Local de casamento: basta preencher numa das duas pessoas.",
        "Pode usar também um ficheiro GEDCOM (.ged) exportado de outro programa.",
    ):
        help_sheet.append([line])
    help_sheet.column_dimensions["A"].width = 110
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
