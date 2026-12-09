from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, require_role
from ..models import ChangeLog, Person, User
from ..web import render

router = APIRouter()

PAGE_SIZE = 50


def _page(request: Request, db: Session, user: User, where, page: int, person: Person | None):
    stmt = select(ChangeLog)
    if where is not None:
        stmt = stmt.where(where)
    entries = db.scalars(
        stmt.order_by(ChangeLog.id.desc()).offset(max(page, 1) * PAGE_SIZE - PAGE_SIZE).limit(PAGE_SIZE + 1)
    ).all()
    return render(
        request,
        "changes.html",
        user=user,
        entries=entries[:PAGE_SIZE],
        has_next=len(entries) > PAGE_SIZE,
        page=max(page, 1),
        person=person,
    )


@router.get("/changes")
def all_changes(
    request: Request,
    page: int = 1,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    return _page(request, db, user, None, page, None)


@router.get("/people/{person_id}/history")
def person_history(
    request: Request,
    person_id: int,
    page: int = 1,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(404)
    return _page(request, db, user, ChangeLog.person_id == person_id, page, person)
