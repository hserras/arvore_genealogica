"""Plano de importação independente do formato (GEDCOM, Excel, CSV) e a sua aplicação à base de dados."""

from dataclasses import dataclass, field

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .dates import FlexDate
from .facts import primary_event
from .genealogy import check_links, get_or_create_place
from .models import (
    FAMILY_EVENT_TYPES,
    LIFE_STATUSES,
    PERSON_EVENT_TYPES,
    RELATIONS,
    SEXES,
    UNION_TYPES,
    Event,
    Family,
    FamilyChild,
    Person,
    Source,
    User,
)
from .textutil import normalize_text


@dataclass
class PlanEvent:
    type: str
    date: FlexDate | None = None
    place: str = ""
    description: str = ""
    notes: str = ""
    source_ref: str = ""
    source_detail: str = ""

    def is_empty(self) -> bool:
        return not (self.date or self.place or self.description or self.notes or self.source_ref)


@dataclass
class PlanPerson:
    ref: str
    given_names: str = ""
    surname: str = ""
    birth_surname: str = ""
    nickname: str = ""
    sex: str = "U"
    life_status: str = "unknown"
    notes: str = ""
    events: list[PlanEvent] = field(default_factory=list)

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.given_names, self.surname) if part)

    def birth_year(self) -> str:
        for event in self.events:
            if event.type == "birth" and event.date:
                return event.date.d1[:4]
        return ""


@dataclass
class PlanFamily:
    partners: list[str]
    union_type: str = "unknown"
    events: list[PlanEvent] = field(default_factory=list)
    children: list[tuple[str, str]] = field(default_factory=list)  # (ref, relação)


@dataclass
class PlanSource:
    ref: str
    title: str = ""
    author: str = ""
    details: str = ""
    url: str = ""
    notes: str = ""


@dataclass
class ImportPlan:
    people: dict[str, PlanPerson] = field(default_factory=dict)
    families: list[PlanFamily] = field(default_factory=list)
    sources: dict[str, PlanSource] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def stats(self) -> dict[str, int]:
        return {
            "people": len(self.people),
            "families": len(self.families),
            "events": sum(len(p.events) for p in self.people.values())
            + sum(len(f.events) for f in self.families),
            "sources": len(self.sources),
        }


@dataclass
class ImportResult:
    people: int = 0
    skipped: int = 0
    families: int = 0
    events: int = 0
    sources: int = 0
    warnings: list[str] = field(default_factory=list)


def _name_key(person: PlanPerson | Person) -> str:
    return normalize_text(" ".join((person.given_names, person.surname)))


def find_duplicates(db: Session, plan: ImportPlan) -> dict[str, int]:
    """Pessoas do plano que parecem já existir (mesmo nome e mesmo ano de nascimento): ref -> id existente."""
    existing: dict[tuple[str, str], int] = {}
    for person in db.scalars(select(Person).options(selectinload(Person.events))):
        birth = primary_event(person, "birth")
        year = birth.date1[:4] if birth and birth.date1 else ""
        existing.setdefault((_name_key(person), year), person.id)
    found = {}
    for ref, planned in plan.people.items():
        match = existing.get((_name_key(planned), planned.birth_year()))
        if match is not None and planned.full_name:
            found[ref] = match
    return found


def _add_event(db, owner, planned: PlanEvent, sources: dict, user: User, kinds: tuple) -> bool:
    if planned.is_empty():
        return False
    event = Event(updated_by_id=user.id)
    if planned.type in kinds:
        event.type = planned.type
        event.description = planned.description[:255]
    else:
        event.type = "other"
        event.description = (planned.description or planned.type)[:255]
    if planned.date:
        event.date_qual = planned.date.qual
        event.date1 = planned.date.d1
        event.date2 = planned.date.d2
        event.sort_key = planned.date.sort_key
    event.place = get_or_create_place(db, planned.place)
    event.notes = planned.notes.strip()
    source = sources.get(planned.source_ref)
    if source is not None:
        event.source = source
        event.source_detail = planned.source_detail[:255]
    owner.events.append(event)
    return True


def _find_family(db: Session, partner_ids: list[int]) -> Family | None:
    first = partner_ids[0]
    if len(partner_ids) == 1:
        stmt = select(Family).where(
            or_(
                (Family.partner1_id == first) & Family.partner2_id.is_(None),
                (Family.partner2_id == first) & Family.partner1_id.is_(None),
            )
        )
    else:
        second = partner_ids[1]
        stmt = select(Family).where(
            or_(
                (Family.partner1_id == first) & (Family.partner2_id == second),
                (Family.partner1_id == second) & (Family.partner2_id == first),
            )
        )
    return db.scalars(stmt).first()


def apply_plan(db: Session, plan: ImportPlan, user: User, skip_duplicates: bool = True) -> ImportResult:
    """Grava o plano. Não faz commit: quem chama decide (assim uma falha desfaz tudo)."""
    result = ImportResult(warnings=list(plan.warnings))
    duplicates = find_duplicates(db, plan) if skip_duplicates else {}

    sources: dict[str, Source] = {}
    for ref, planned in plan.sources.items():
        source = Source(
            title=(planned.title or "(sem título)")[:255],
            author=planned.author[:255],
            details=planned.details,
            url=planned.url[:500] if planned.url.lower().startswith(("http://", "https://")) else "",
            notes=planned.notes,
            updated_by_id=user.id,
        )
        db.add(source)
        sources[ref] = source
        result.sources += 1

    people: dict[str, Person] = {}
    for ref, planned in plan.people.items():
        if ref in duplicates:
            people[ref] = db.get(Person, duplicates[ref])
            result.skipped += 1
            continue
        person = Person(
            given_names=planned.given_names[:200],
            surname=planned.surname[:200],
            birth_surname=planned.birth_surname[:200],
            nickname=planned.nickname[:120],
            sex=planned.sex if planned.sex in SEXES else "U",
            life_status=planned.life_status if planned.life_status in LIFE_STATUSES else "unknown",
            notes=planned.notes,
            updated_by_id=user.id,
        )
        db.add(person)
        for event in planned.events:
            if _add_event(db, person, event, sources, user, PERSON_EVENT_TYPES):
                result.events += 1
            if event.type == "death" and not event.is_empty():
                person.life_status = "deceased"
        people[ref] = person
        result.people += 1
    db.flush()

    for planned in plan.families:
        partners = [people[ref] for ref in planned.partners if ref in people][:2]
        partners = list(dict.fromkeys(partners))
        if not partners:
            result.warnings.append("Uma família sem parceiros foi ignorada (os filhos ficam sem pais).")
            continue
        partner_ids = [p.id for p in partners]
        family = _find_family(db, partner_ids)
        is_new = family is None
        if is_new:
            family = Family(
                partner1=partners[0],
                partner2=partners[1] if len(partners) > 1 else None,
                union_type=planned.union_type if planned.union_type in UNION_TYPES else "unknown",
                updated_by_id=user.id,
            )
            db.add(family)
            result.families += 1
            for event in planned.events:
                if _add_event(db, family, event, sources, user, FAMILY_EVENT_TYPES):
                    result.events += 1
            db.flush()
        for ref, relation in planned.children:
            child = people.get(ref)
            if child is None:
                continue
            if db.get(FamilyChild, (family.id, child.id)) is not None:
                continue
            error = check_links(db, partner_ids, [child.id])
            if error:
                result.warnings.append(
                    f"Filho/a «{child.display_name}» não foi ligado a uma família: "
                    + ("a ligação criaria um ciclo entre antepassados." if error == "err_cycle"
                       else "pais e filho inválidos.")
                )
                continue
            family.children.append(
                FamilyChild(person=child, relation=relation if relation in RELATIONS else "biological")
            )
            db.flush()
    return result
