from datetime import timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, optional_user, require_user
from ..i18n import SUPPORTED
from ..models import User, utcnow
from ..security import DUMMY_HASH, hash_password, password_error, verify_password
from ..web import (
    client_ip,
    flash,
    pw_fingerprint,
    render,
    reset_session,
    safe_next,
    verify_csrf,
)

router = APIRouter()


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


@router.get("/login")
def login_form(request: Request, next: str = "/", user: User | None = Depends(optional_user)):
    next_url = safe_next(next)
    if user:
        return _redirect(next_url)
    return render(request, "login.html", next=next_url)


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
    next: str = Form("/"),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    settings = request.app.state.settings
    limiter = request.app.state.limiter
    ip = client_ip(request)
    next_url = safe_next(next)

    if limiter.blocked(ip):
        return render(request, "login.html", status_code=429, error="err_too_many", next=next_url)

    user = db.scalar(select(User).where(User.username == username.strip().lower()))
    now = utcnow()
    locked = user is not None and user.locked_until is not None and user.locked_until > now
    valid = verify_password(user.password_hash if user else DUMMY_HASH, password)

    if user is None or locked or not valid or not user.is_active:
        limiter.record(ip)
        if user is not None and not locked and not valid:
            user.failed_attempts += 1
            if user.failed_attempts >= settings.max_failed_logins:
                user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
                user.failed_attempts = 0
            db.commit()
        return render(request, "login.html", status_code=401, error="err_login", next=next_url)

    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    db.commit()
    limiter.reset(ip)
    reset_session(request)
    request.session["uid"] = user.id
    request.session["pw"] = pw_fingerprint(user.password_hash)
    return _redirect(next_url)


@router.post("/logout")
def logout(request: Request, csrf_token: str = Form("")):
    verify_csrf(request, csrf_token)
    reset_session(request)
    return _redirect("/login")


@router.get("/lang/{code}")
def set_language(request: Request, code: str, next: str = "/"):
    if code in SUPPORTED:
        request.session["lang"] = code
    return _redirect(safe_next(next))


@router.get("/account/password")
def password_form(request: Request, user: User = Depends(require_user)):
    return render(request, "password.html", user=user)


@router.post("/account/password")
def password_submit(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(""),
    confirm_password: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    error = None
    if not verify_password(user.password_hash, current_password):
        error = "err_current_password"
    elif new_password != confirm_password:
        error = "err_password_mismatch"
    else:
        error = password_error(new_password)
    if error:
        return render(request, "password.html", status_code=400, user=user, error=error)

    user.password_hash = hash_password(new_password)
    db.commit()
    request.session["pw"] = pw_fingerprint(user.password_hash)
    flash(request, "flash_password_changed")
    return _redirect("/account/password")
