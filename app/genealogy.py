from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .models import Family, FamilyChild, Person, Place


def get_or_create_place(db: Session, name: str) -> Place | None:
    name = " ".join(name.split())[:255]
    if not name:
        return None
    place = db.scalar(select(Place).where(Place.name == name))
    if place is None:
        place = Place(name=name)
        db.add(place)
        db.flush()
    return place


def ancestor_ids(db: Session, person_id: int) -> set[int]:
    """Todos os antepassados (pais, avós, ...) de uma pessoa."""
    seen: set[int] = set()
    frontier = {person_id}
    while frontier:
        family_ids = db.scalars(
            select(FamilyChild.family_id).where(FamilyChild.person_id.in_(frontier))
        ).all()
        if not family_ids:
            break
        rows = db.execute(
            select(Family.partner1_id, Family.partner2_id).where(Family.id.in_(family_ids))
        ).all()
        parents = {pid for row in rows for pid in row if pid is not None} - seen
        seen |= parents
        frontier = parents
    return seen


def check_links(db: Session, partner_ids: list[int], child_ids: list[int]) -> str | None:
    """Valida parceiros e filhos de uma família. Devolve a chave de erro ou None."""
    if not partner_ids:
        return "err_family_needs_partner"
    if len(set(partner_ids)) != len(partner_ids):
        return "err_partner_same"
    if any(db.get(Person, pid) is None for pid in partner_ids + child_ids):
        return "err_person_not_found"
    for child_id in child_ids:
        if child_id in partner_ids:
            return "err_child_is_partner"
        if any(child_id in ancestor_ids(db, pid) for pid in partner_ids):
            return "err_cycle"
    return None


def birth_sort_key(person: Person) -> int:
    """Chave de ordenação pelo nascimento; pessoas sem data de nascimento ficam no fim."""
    keys = [e.sort_key for e in person.events if e.type == "birth" and e.sort_key]
    return min(keys, default=10**9)


def unions_of(db: Session, person: Person) -> list[Family]:
    return list(
        db.scalars(
            select(Family)
            .where(or_(Family.partner1_id == person.id, Family.partner2_id == person.id))
            .order_by(Family.id)
        )
    )


def people_options(db: Session) -> list[Person]:
    return list(
        db.scalars(
            select(Person)
            .options(selectinload(Person.events))
            .order_by(func.lower(Person.surname), func.lower(Person.given_names), Person.id)
        )
    )
