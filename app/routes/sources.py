from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_db, require_role, require_user
from ..models import Event, Source, User, sorted_events
from ..web import flash, render, verify_csrf

router = APIRouter(prefix="/sources")


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _get_source(db: Session, source_id: int) -> Source:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(404)
    return source


def _form_data(title, author, details, url, notes) -> dict:
    return {
        "title": title.strip()[:255],
        "author": author.strip()[:255],
        "details": details.strip(),
        "url": url.strip()[:500],
        "notes": notes.strip(),
    }


def _form_error(form: dict) -> str | None:
    if not form["title"]:
        return "err_title_required"
    url = form["url"]
    if url and (not url.lower().startswith(("http://", "https://")) or any(c.isspace() for c in url)):
        return "err_url_invalid"
    return None


def _form_page(request, user, source, form, error=None, status_code=200):
    return render(
        request, "source_form.html", status_code=status_code, user=user, source=source, form=form, error=error
    )


@router.get("")
def list_sources(
    request: Request,
    q: str = "",
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    stmt = select(Source)
    for term in q.split()[:5]:
        stmt = stmt.where(
            or_(Source.title.icontains(term, autoescape=True), Source.author.icontains(term, autoescape=True))
        )
    sources = db.scalars(stmt.order_by(func.lower(Source.title), Source.id).limit(500)).all()
    return render(request, "sources.html", user=user, sources=sources, q=q)


@router.get("/new")
def new_source_form(request: Request, user: User = Depends(require_role("editor"))):
    return _form_page(request, user, None, _form_data("", "", "", "", ""))


@router.post("/new")
def create_source(
    request: Request,
    title: str = Form(""),
    author: str = Form(""),
    details: str = Form(""),
    url: str = Form(""),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    form = _form_data(title, author, details, url, notes)
    error = _form_error(form)
    if error:
        return _form_page(request, user, None, form, error, 400)
    source = Source(**form, updated_by_id=user.id)
    db.add(source)
    db.commit()
    flash(request, "flash_source_created")
    return _redirect(f"/sources/{source.id}")


@router.get("/{source_id}")
def source_detail(
    request: Request,
    source_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    source = _get_source(db, source_id)
    events = db.scalars(
        select(Event)
        .where(Event.source_id == source_id)
        .options(selectinload(Event.person), selectinload(Event.family))
    ).all()
    return render(request, "source.html", user=user, source=source, events=sorted_events(events))


@router.get("/{source_id}/edit")
def edit_source_form(
    request: Request,
    source_id: int,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    source = _get_source(db, source_id)
    form = _form_data(source.title, source.author, source.details, source.url, source.notes)
    return _form_page(request, user, source, form)


@router.post("/{source_id}/edit")
def update_source(
    request: Request,
    source_id: int,
    title: str = Form(""),
    author: str = Form(""),
    details: str = Form(""),
    url: str = Form(""),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    source = _get_source(db, source_id)
    form = _form_data(title, author, details, url, notes)
    error = _form_error(form)
    if error:
        return _form_page(request, user, source, form, error, 400)
    for key, value in form.items():
        setattr(source, key, value)
    source.updated_by_id = user.id
    db.commit()
    flash(request, "flash_source_updated")
    return _redirect(f"/sources/{source_id}")


@router.post("/{source_id}/delete")
def delete_source(
    request: Request,
    source_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    db.delete(_get_source(db, source_id))
    db.commit()
    flash(request, "flash_source_deleted")
    return _redirect("/sources")
