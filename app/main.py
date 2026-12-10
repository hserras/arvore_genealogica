import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import audit  # noqa: F401  (regista os listeners do registo de alterações)
from .backup import backup_loop
from .config import EXAMPLE_ADMIN_PASSWORD, Settings, ensure_writable
from .db import Database
from .i18n import TRANSLATIONS
from .models import User
from .routes import admin, auth, changes, data, events, families, media, pages, people, sources
from .routes import backup as backup_routes
from .security import FailureLimiter, hash_password, password_error
from .web import BASE_DIR, Forbidden, NotAuthenticated, render

logger = logging.getLogger("arvore")

CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'self'"
)


def bootstrap_admin(db: Database, settings: Settings) -> None:
    """Cria o primeiro administrador a partir do ambiente, se ainda não existirem utilizadores."""
    if not (settings.admin_username and settings.admin_password):
        return
    with db.session_factory() as session:
        if session.scalar(select(func.count(User.id))):
            return
        if settings.admin_password == EXAMPLE_ADMIN_PASSWORD or password_error(settings.admin_password):
            raise RuntimeError(
                "ADMIN_PASSWORD é fraca ou é o valor de exemplo. Defina uma palavra-passe própria "
                "(mínimo 10 caracteres, com letras e números ou símbolos) no ficheiro .env."
            )
        session.add(
            User(
                username=settings.admin_username.strip().lower(),
                display_name=settings.admin_username,
                role="admin",
                password_hash=hash_password(settings.admin_password),
            )
        )
        session.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    ensure_writable(settings.data_dir)

    db = Database(settings.db_path)
    db.upgrade()
    bootstrap_admin(db, settings)
    if not settings.cookie_secure:
        logger.warning(
            "COOKIE_SECURE=false: as sessões funcionam em HTTP simples. Use apenas em testes na rede local."
        )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(backup_loop(settings)) if settings.backup_enabled else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(
        title="Árvore Genealógica", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.settings = settings
    app.state.db = db
    app.state.limiter = FailureLimiter()

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        declared = request.headers.get("content-length", "")
        if request.method == "POST" and declared.isdigit() and int(declared) > settings.max_upload_bytes + 1024 * 1024:
            return PlainTextResponse("Request body too large", status_code=413)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=15552000")
        if request.url.path != "/healthz":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.resolve_secret_key(),
        session_cookie="arvore_session",
        max_age=settings.session_max_age,
        same_site="lax",
        https_only=settings.cookie_secure,
    )

    @app.exception_handler(NotAuthenticated)
    async def _not_authenticated(request: Request, _exc: NotAuthenticated):
        target = request.url.path if request.method == "GET" else "/"
        return RedirectResponse(f"/login?next={quote(target)}", status_code=303)

    @app.exception_handler(Forbidden)
    async def _forbidden(request: Request, exc: Forbidden):
        key = "err_csrf" if str(exc) == "csrf" else "err_403"
        return render(request, "error.html", status_code=403, message=key)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        key = f"err_{exc.status_code}"
        if key not in TRANSLATIONS["pt"]:
            key = "err_generic"
        return render(request, "error.html", status_code=exc.status_code, message=key)

    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
    app.include_router(pages.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(people.router)
    app.include_router(families.router)
    app.include_router(events.router)
    app.include_router(media.router)
    app.include_router(sources.router)
    app.include_router(changes.router)
    app.include_router(backup_routes.router)
    app.include_router(data.router)
    return app
