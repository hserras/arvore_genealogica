import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, require_role
from ..models import ROLES, User
from ..security import hash_password, password_error
from ..web import flash, render, verify_csrf

router = APIRouter(prefix="/admin/users")

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,64}$")


def _back() -> RedirectResponse:
    return RedirectResponse("/admin/users", status_code=303)


def _users_page(request: Request, db: Session, admin: User, status_code: int = 200, **ctx):
    users = db.scalars(select(User).order_by(User.username)).all()
    return render(
        request, "users.html", status_code=status_code, user=admin, users=users, roles=ROLES, **ctx
    )


def _target(db: Session, user_id: int, admin: User) -> User | None:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404)
    return None if target.id == admin.id else target


@router.get("")
def list_users(
    request: Request, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    return _users_page(request, db, admin)


@router.post("")
def create_user(
    request: Request,
    username: str = Form(""),
    display_name: str = Form(""),
    role: str = Form("viewer"),
    password: str = Form(""),
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    username = username.strip().lower()
    error = None
    if not USERNAME_RE.match(username):
        error = "err_username_invalid"
    elif role not in ROLES:
        error = "err_role_invalid"
    elif db.scalar(select(User.id).where(User.username == username)):
        error = "err_username_taken"
    else:
        error = password_error(password)
    if error:
        return _users_page(request, db, admin, status_code=400, error=error)

    db.add(
        User(
            username=username,
            display_name=display_name.strip()[:120],
            role=role,
            password_hash=hash_password(password),
        )
    )
    db.commit()
    flash(request, "flash_user_created")
    return _back()


@router.post("/{user_id}/update")
def update_user(
    request: Request,
    user_id: int,
    role: str = Form(...),
    is_active: str = Form("1"),
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    target = _target(db, user_id, admin)
    if target is None:
        flash(request, "err_self", "error")
        return _back()
    if role not in ROLES:
        flash(request, "err_role_invalid", "error")
        return _back()
    target.role = role
    target.is_active = is_active == "1"
    db.commit()
    flash(request, "flash_user_updated")
    return _back()


@router.post("/{user_id}/password")
def reset_user_password(
    request: Request,
    user_id: int,
    new_password: str = Form(""),
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    target = _target(db, user_id, admin)
    if target is None:
        flash(request, "err_self", "error")
        return _back()
    error = password_error(new_password)
    if error:
        flash(request, error, "error")
        return _back()
    target.password_hash = hash_password(new_password)
    target.failed_attempts = 0
    target.locked_until = None
    db.commit()
    flash(request, "flash_password_reset")
    return _back()


@router.post("/{user_id}/delete")
def delete_user(
    request: Request,
    user_id: int,
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    target = _target(db, user_id, admin)
    if target is None:
        flash(request, "err_self", "error")
        return _back()
    db.delete(target)
    db.commit()
    flash(request, "flash_user_deleted")
    return _back()
