from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..dates import input_text, parse_date
from ..deps import get_db, require_role
from ..genealogy import get_or_create_place
from ..models import (
    FAMILY_EVENT_TYPES,
    PERSON_EVENT_TYPES,
    Event,
    Family,
    Person,
    Place,
    Source,
    User,
)
from ..web import flash, render, verify_csrf

router = APIRouter()

EMPTY_FORM = {
    "type": "",
    "date": "",
    "place": "",
    "description": "",
    "notes": "",
    "source_id": "",
    "source_detail": "",
}


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _owner(db: Session, kind: str, owner_id: int) -> Person | Family:
    owner = db.get(Person if kind == "person" else Family, owner_id)
    if owner is None:
        raise HTTPException(404)
    return owner


def _owner_url(kind: str, owner_id: int) -> str:
    return f"/people/{owner_id}" if kind == "person" else f"/families/{owner_id}"


def _owner_label(kind: str, owner: Person | Family) -> str:
    return owner.display_name if kind == "person" else owner.label


def _page(request, db, user, kind, owner, event=None, form=None, error=None, status_code=200):
    if form is None:
        form = dict(EMPTY_FORM)
        if event is not None:
            form = {
                "type": event.type,
                "date": input_text(event.date_qual, event.date1, event.date2),
                "place": event.place.name if event.place else "",
                "description": event.description,
                "notes": event.notes,
                "source_id": str(event.source_id or ""),
                "source_detail": event.source_detail,
            }
    return render(
        request,
        "event_form.html",
        status_code=status_code,
        user=user,
        kind=kind,
        owner=owner,
        owner_label=_owner_label(kind, owner),
        owner_url=_owner_url(kind, owner.id),
        event=event,
        form=form,
        error=error,
        types=PERSON_EVENT_TYPES if kind == "person" else FAMILY_EVENT_TYPES,
        places=db.scalars(select(Place.name).order_by(Place.name)).all(),
        sources=db.scalars(select(Source).order_by(func.lower(Source.title), Source.id)).all(),
    )


def _apply(db: Session, event: Event, kind: str, form: dict, user: User) -> str | None:
    allowed = PERSON_EVENT_TYPES if kind == "person" else FAMILY_EVENT_TYPES
    if form["type"] not in allowed:
        return "err_event_type"
    try:
        parsed = parse_date(form["date"])
    except ValueError:
        return "err_date_invalid"
    source_id = form["source_id"].strip()
    source = None
    if source_id:
        source = db.get(Source, int(source_id)) if source_id.isdigit() else None
        if source is None:
            return "err_source_not_found"
    event.type = form["type"]
    event.date_qual = parsed.qual if parsed else None
    event.date1 = parsed.d1 if parsed else None
    event.date2 = parsed.d2 if parsed else None
    event.sort_key = parsed.sort_key if parsed else None
    event.place = get_or_create_place(db, form["place"])
    event.source = source
    event.source_detail = form["source_detail"].strip()[:255] if source else ""
    event.description = form["description"].strip()[:255]
    event.notes = form["notes"].strip()
    event.updated_by_id = user.id
    if kind == "person" and event.type == "death":
        person = db.get(Person, event.person_id)
        if person is not None:
            person.life_status = "deceased"
    return None


def _new_form(request, db, user, kind, owner_id):
    return _page(request, db, user, kind, _owner(db, kind, owner_id))


def _create(request, db, user, kind, owner_id, form):
    owner = _owner(db, kind, owner_id)
    event = Event(**{"person_id" if kind == "person" else "family_id": owner.id})
    error = _apply(db, event, kind, form, user)
    if error:
        db.rollback()
        return _page(request, db, user, kind, owner, form=form, error=error, status_code=400)
    db.add(event)
    db.commit()
    flash(request, "flash_event_saved")
    return _redirect(_owner_url(kind, owner.id))


@router.get("/people/{person_id}/events/new")
def new_person_event(
    request: Request,
    person_id: int,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    return _new_form(request, db, user, "person", person_id)


def event_form(
    type: str = Form(""),
    date: str = Form(""),
    place: str = Form(""),
    description: str = Form(""),
    notes: str = Form(""),
    source_id: str = Form(""),
    source_detail: str = Form(""),
) -> dict:
    return {
        "type": type,
        "date": date,
        "place": place,
        "description": description,
        "notes": notes,
        "source_id": source_id,
        "source_detail": source_detail,
    }


@router.post("/people/{person_id}/events")
def create_person_event(
    request: Request,
    person_id: int,
    form: dict = Depends(event_form),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    return _create(request, db, user, "person", person_id, form)


@router.get("/families/{family_id}/events/new")
def new_family_event(
    request: Request,
    family_id: int,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    return _new_form(request, db, user, "family", family_id)


@router.post("/families/{family_id}/events")
def create_family_event(
    request: Request,
    family_id: int,
    form: dict = Depends(event_form),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    return _create(request, db, user, "family", family_id, form)


def _event_context(db: Session, event_id: int) -> tuple[Event, str, Person | Family]:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(404)
    kind = "person" if event.person_id is not None else "family"
    return event, kind, event.person if kind == "person" else event.family


@router.get("/events/{event_id}/edit")
def edit_event_form(
    request: Request,
    event_id: int,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    event, kind, owner = _event_context(db, event_id)
    return _page(request, db, user, kind, owner, event=event)


@router.post("/events/{event_id}/edit")
def update_event(
    request: Request,
    event_id: int,
    form: dict = Depends(event_form),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    event, kind, owner = _event_context(db, event_id)
    error = _apply(db, event, kind, form, user)
    if error:
        db.rollback()
        return _page(request, db, user, kind, owner, event=event, form=form, error=error, status_code=400)
    db.commit()
    flash(request, "flash_event_saved")
    return _redirect(_owner_url(kind, owner.id))


@router.post("/events/{event_id}/delete")
def delete_event(
    request: Request,
    event_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    event, kind, owner = _event_context(db, event_id)
    url = _owner_url(kind, owner.id)
    db.delete(event)
    db.commit()
    flash(request, "flash_event_deleted")
    return _redirect(url)
