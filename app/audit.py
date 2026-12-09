"""Registo automático de quem alterou o quê e quando (tabela change_log)."""

from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from .models import ChangeLog, Event, Family, FamilyChild, Media, Person, Source, utcnow

# include_collections=False evita registar uma "atualização" da família só porque se adicionou um filho
TRACKED = {
    Person: ("person", False),
    Family: ("family", False),
    FamilyChild: ("child", False),
    Event: ("event", False),
    Media: ("media", True),
    Source: ("source", False),
}


def describe(obj) -> tuple[int | None, int | None, str]:
    """(entity_id, person_id relacionado, resumo); usa apenas colunas, sem carregar relações."""
    if isinstance(obj, Person):
        return obj.id, obj.id, obj.display_name
    if isinstance(obj, Family):
        return obj.id, None, ""
    if isinstance(obj, FamilyChild):
        return obj.family_id, obj.person_id, f"{obj.family_id}:{obj.person_id}"
    if isinstance(obj, Event):
        return obj.id, obj.person_id, obj.type
    if isinstance(obj, Media):
        return obj.id, None, obj.caption or obj.original_name
    return obj.id, None, obj.title


@event.listens_for(Session, "after_flush")
def _record_changes(session: Session, _flush_context) -> None:
    actor = session.info.get("actor")
    user_id, username = actor if actor else (None, "")
    entries = []

    def add(action: str, obj) -> None:
        entity_type = TRACKED[type(obj)][0]
        entity_id, person_id, summary = describe(obj)
        entries.append(
            {
                "at": utcnow(),
                "user_id": user_id,
                "username": username,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "person_id": person_id,
                "summary": (summary or "")[:255],
            }
        )

    for obj in session.new:
        if type(obj) in TRACKED:
            add("create", obj)
    for obj in session.dirty:
        spec = TRACKED.get(type(obj))
        if spec and session.is_modified(obj, include_collections=spec[1]):
            add("update", obj)
    for obj in session.deleted:
        if type(obj) in TRACKED:
            add("delete", obj)

    if entries:
        session.connection().execute(insert(ChangeLog.__table__), entries)
