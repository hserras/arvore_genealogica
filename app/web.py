import hashlib
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .dates import format_date
from .i18n import SUPPORTED, parse_accept_language, translator
from .models import User
from .security import new_csrf_token, tokens_match

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@lru_cache(maxsize=8)
def _zone(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def format_datetime(value: datetime | None, zone_name: str) -> str:
    """Os instantes são guardados em UTC (sem fuso); mostra-os no fuso configurado."""
    if value is None:
        return ""
    local = value.replace(tzinfo=timezone.utc).astimezone(_zone(zone_name))
    return local.strftime("%Y-%m-%d %H:%M")


class NotAuthenticated(Exception):
    pass


class Forbidden(Exception):
    pass


def pw_fingerprint(password_hash: str) -> str:
    """Muda sempre que a palavra-passe muda, invalidando sessões antigas."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def get_lang(request: Request) -> str:
    lang = request.session.get("lang")
    if lang in SUPPORTED:
        return lang
    return parse_accept_language(
        request.headers.get("accept-language", ""), request.app.state.settings.default_lang
    )


def get_csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = new_csrf_token()
        request.session["csrf"] = token
    return token


def verify_csrf(request: Request, token: str) -> None:
    if not tokens_match(request.session.get("csrf", ""), token):
        raise Forbidden("csrf")


def reset_session(request: Request) -> None:
    lang = request.session.get("lang")
    request.session.clear()
    if lang:
        request.session["lang"] = lang


def flash(request: Request, key: str, category: str = "success") -> None:
    request.session.setdefault("flashes", []).append([category, key])


def safe_next(target: str | None) -> str:
    if target and target.startswith("/") and not target.startswith(("//", "/\\")):
        return target
    return "/"


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def render(
    request: Request,
    name: str,
    status_code: int = 200,
    user: User | None = None,
    **context,
) -> HTMLResponse:
    lang = get_lang(request)
    context.update(
        user=user or getattr(request.state, "user", None),
        t=translator(lang),
        lang=lang,
        csrf_token=get_csrf_token(request),
        fmt_date=lambda event: format_date(event.date_qual, event.date1, event.date2, lang),
        fmt_dt=lambda value: format_datetime(value, request.app.state.settings.timezone),
        flashes=request.session.pop("flashes", []),
    )
    return templates.TemplateResponse(request, name, context, status_code=status_code)
