"""Campos-resumo da pessoa (nascimento, falecimento, sepultura, profissão) apoiados em eventos.

O formulário mostra estes campos diretamente, mas os dados continuam a viver nos eventos, para a árvore,
o histórico e a lista de eventos usarem sempre a mesma informação.
"""

from datetime import date

from sqlalchemy.orm import Session

from .dates import input_text, parse_date
from .genealogy import get_or_create_place
from .models import LIFE_STATUSES, Event, Person, User, sorted_events

FACT_FIELDS = (
    "birth_date", "birth_place", "death_date", "death_place", "death_cause",
    "burial_date", "burial_place", "occupation",
)
DEATH_FIELDS = ("death_date", "death_place", "death_cause")
_DATE_ERRORS = (
    ("birth_date", "err_birth_date"),
    ("death_date", "err_death_date"),
    ("burial_date", "err_burial_date"),
)


def primary_event(person: Person, kind: str) -> Event | None:
    """O evento principal de um tipo: o mais antigo com data; sem datas, o primeiro criado."""
    for event in sorted_events(person.events):
        if event.type == kind:
            return event
    return None


def summary(person: Person, today: date | None = None) -> dict:
    """Eventos principais e idade, para mostrar na ficha e no painel lateral."""
    return {
        "birth": primary_event(person, "birth"),
        "death": primary_event(person, "death"),
        "burial": primary_event(person, "burial"),
        "occupation": primary_event(person, "occupation"),
        "age": age_of(person, today or date.today()),
    }


def load_facts(person: Person) -> dict[str, str]:
    birth, death = primary_event(person, "birth"), primary_event(person, "death")
    burial, occupation = primary_event(person, "burial"), primary_event(person, "occupation")

    def when(event: Event | None) -> str:
        return input_text(event.date_qual, event.date1, event.date2) if event else ""

    def where(event: Event | None) -> str:
        return event.place.name if event and event.place else ""

    return {
        "birth_date": when(birth),
        "birth_place": where(birth),
        "death_date": when(death),
        "death_place": where(death),
        "death_cause": death.description if death else "",
        "burial_date": when(burial),
        "burial_place": where(burial),
        "occupation": occupation.description if occupation else "",
    }


def clean_facts(raw: dict) -> dict[str, str | None]:
    """Limpa os campos recebidos. None = o campo nem foi enviado (não se mexe no evento correspondente)."""
    limits = {"birth_date": 60, "death_date": 60, "burial_date": 60, "occupation": 255, "death_cause": 255}
    return {
        name: None if raw.get(name) is None else str(raw[name]).strip()[: limits.get(name, 255)]
        for name in FACT_FIELDS
    }


def facts_error(facts: dict[str, str | None], life_status: str | None) -> str | None:
    if life_status is not None and life_status not in LIFE_STATUSES:
        return "err_life_status_invalid"
    for field, key in _DATE_ERRORS:
        try:
            parse_date(facts[field])
        except ValueError:
            return key
    if life_status == "living" and any(facts[field] for field in DEATH_FIELDS):
        return "err_living_with_death"
    return None


def _is_empty(event: Event) -> bool:
    # O local verifica-se pela relação: a coluna place_id só é atualizada na gravação
    return not (event.date1 or event.place or event.description or event.notes or event.source_id)


def _upsert(db: Session, person: Person, kind: str, user: User, *, date_text=None, place=None, description=None):
    """Cria ou atualiza o evento principal; None = campo não gerido pelo formulário (fica como está)."""
    managed = [value for value in (date_text, place, description) if value is not None]
    if not managed:
        return
    has_data = any(managed)
    event = primary_event(person, kind)
    if event is None:
        if not has_data:
            return
        event = Event(type=kind)
        person.events.append(event)
    if date_text is not None:
        parsed = parse_date(date_text)
        event.date_qual = parsed.qual if parsed else None
        event.date1 = parsed.d1 if parsed else None
        event.date2 = parsed.d2 if parsed else None
        event.sort_key = parsed.sort_key if parsed else None
    if place is not None:
        event.place = get_or_create_place(db, place)
    if description is not None:
        event.description = description
    event.updated_by_id = user.id
    # Um evento que fica sem nada (nem fonte nem notas) deixa de fazer sentido
    if not has_data and event.id is not None and _is_empty(event):
        person.events.remove(event)


def apply_facts(
    db: Session, person: Person, facts: dict[str, str | None], life_status: str | None, user: User
) -> None:
    """Grava os campos-resumo. Os dados têm de ter sido validados com `facts_error`."""
    if any(facts[field] for field in DEATH_FIELDS):
        person.life_status = "deceased"
    elif life_status is not None:
        person.life_status = life_status
    _upsert(db, person, "birth", user, date_text=facts["birth_date"], place=facts["birth_place"])
    _upsert(
        db, person, "death", user,
        date_text=facts["death_date"], place=facts["death_place"], description=facts["death_cause"],
    )
    _upsert(db, person, "burial", user, date_text=facts["burial_date"], place=facts["burial_place"])
    _upsert(db, person, "occupation", user, description=facts["occupation"])


def _parts(iso: str) -> tuple[int, int | None, int | None]:
    numbers = [int(piece) for piece in iso.split("-")]
    return (numbers[0], *(numbers[1:] + [None, None])[:2])


def age_of(person: Person, today: date) -> tuple[int, bool] | None:
    """(anos, exata?). Só calcula se se sabe que a pessoa está viva (até hoje) ou a data de falecimento."""
    birth = primary_event(person, "birth")
    if birth is None or not birth.date1:
        return None
    if person.life_status == "living":
        end_iso, end_qual = today.isoformat(), None
    elif person.life_status == "deceased":
        death = primary_event(person, "death")
        if death is None or not death.date1:
            return None
        end_iso, end_qual = death.date1, death.date_qual
    else:
        return None

    by, bm, bd = _parts(birth.date1)
    ey, em, ed = _parts(end_iso)
    years = ey - by
    if bm and em and (em, ed or 0) < (bm, bd or 0):
        years -= 1
    if years < 0:
        return None
    exact = all((bm, bd, em, ed)) and not birth.date_qual and not end_qual
    return years, bool(exact)
