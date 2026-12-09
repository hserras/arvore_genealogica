from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from ..backup import backup_file, create_backup, directory_size, list_backups
from ..deps import require_role
from ..models import User
from ..web import flash, render, verify_csrf

router = APIRouter(prefix="/admin/backup")


def _redirect() -> RedirectResponse:
    return RedirectResponse("/admin/backup", status_code=303)


@router.get("")
def backup_page(request: Request, admin: User = Depends(require_role("admin"))):
    settings = request.app.state.settings
    return render(
        request,
        "backup.html",
        user=admin,
        backups=list_backups(settings),
        db_size=settings.db_path.stat().st_size if settings.db_path.is_file() else 0,
        media_size=directory_size(settings.media_dir),
        settings=settings,
    )


@router.post("")
def create(
    request: Request,
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
):
    verify_csrf(request, csrf_token)
    try:
        create_backup(request.app.state.settings)
    except Exception:
        flash(request, "err_backup_failed", "error")
    else:
        flash(request, "flash_backup_created")
    return _redirect()


@router.get("/{name}")
def download(request: Request, name: str, admin: User = Depends(require_role("admin"))):
    path = backup_file(request.app.state.settings, name)
    if path is None:
        raise HTTPException(404)
    return FileResponse(path, media_type="application/zip", filename=name)


@router.post("/{name}/delete")
def delete(
    request: Request,
    name: str,
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
):
    verify_csrf(request, csrf_token)
    path = backup_file(request.app.state.settings, name)
    if path is None:
        raise HTTPException(404)
    path.unlink(missing_ok=True)
    flash(request, "flash_backup_deleted")
    return _redirect()
