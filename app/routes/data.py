import re
import secrets
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from ..backup import create_backup
from ..deps import get_db, require_role
from ..gedcom import GedcomError, export_gedcom, read_gedcom
from ..importing import ImportPlan, apply_plan, find_duplicates
from ..models import User
from ..sheets import SheetError, build_template, read_sheet
from ..web import flash, render, verify_csrf

router = APIRouter(prefix="/admin/data")

ALLOWED = (".ged", ".xlsx", ".csv")
TOKEN_RE = re.compile(r"^[a-f0-9]{32}$")
KEEP_SECONDS = 24 * 3600
WARNING_LIMIT = 100


def _imports_dir(request: Request) -> Path:
    path = request.app.state.settings.data_dir / "imports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cleanup(directory: Path) -> None:
    limit = time.time() - KEEP_SECONDS
    for path in directory.iterdir():
        if path.is_file() and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)


def _read_plan(path: Path) -> ImportPlan:
    data = path.read_bytes()
    return read_gedcom(data) if path.suffix == ".ged" else read_sheet(data, path.name)


def _stored_file(request: Request, token: str) -> Path | None:
    if not TOKEN_RE.match(token):
        return None
    matches = [p for p in _imports_dir(request).glob(f"{token}.*") if p.suffix in ALLOWED]
    return matches[0] if matches else None


def _page(request: Request, user: User, **context):
    return render(request, "data.html", user=user, **context)


@router.get("")
def data_page(request: Request, admin: User = Depends(require_role("admin"))):
    return _page(request, admin)


@router.get("/export.ged")
def export(request: Request, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    content = export_gedcom(db)
    name = f"arvore-{datetime.now():%Y%m%d}.ged"
    return Response(
        b"\xef\xbb\xbf" + content.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/template.xlsx")
def template(admin: User = Depends(require_role("admin"))):
    return Response(
        build_template(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="modelo-importacao.xlsx"'},
    )


@router.post("/preview")
def preview(
    request: Request,
    file: UploadFile | None = File(None),
    skip_duplicates: str = Form(""),
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    if file is None or not file.filename:
        return _page(request, admin, error="err_import_empty", status_code=400)
    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED:
        return _page(request, admin, error="err_import_ext", status_code=400)
    limit = request.app.state.settings.max_upload_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        return _page(request, admin, error="err_media_too_large", status_code=400)

    directory = _imports_dir(request)
    _cleanup(directory)
    token = secrets.token_hex(16)
    path = directory / f"{token}{suffix}"
    path.write_bytes(data)
    try:
        plan = _read_plan(path)
    except (GedcomError, SheetError) as exc:
        path.unlink(missing_ok=True)
        return _page(request, admin, error_text=str(exc), status_code=400)
    except Exception:
        path.unlink(missing_ok=True)
        return _page(request, admin, error="err_import_unreadable", status_code=400)

    skip = bool(skip_duplicates)
    duplicates = find_duplicates(db, plan) if skip else {}
    return render(
        request,
        "import_preview.html",
        user=admin,
        token=token,
        filename=Path(file.filename).name,
        stats=plan.stats(),
        duplicates=len(duplicates),
        skip=skip,
        warnings=plan.warnings[:WARNING_LIMIT],
        more_warnings=max(0, len(plan.warnings) - WARNING_LIMIT),
        sample=list(plan.people.values())[:12],
    )


@router.post("/import")
def run_import(
    request: Request,
    token: str = Form(""),
    skip_duplicates: str = Form(""),
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    path = _stored_file(request, token)
    if path is None:
        return _page(request, admin, error="err_import_expired", status_code=400)
    settings = request.app.state.settings
    try:
        plan = _read_plan(path)
        create_backup(settings)  # rede de segurança: a importação é desfeita restaurando esta cópia
        result = apply_plan(db, plan, admin, skip_duplicates=bool(skip_duplicates))
        db.commit()
    except (GedcomError, SheetError) as exc:
        db.rollback()
        return _page(request, admin, error_text=str(exc), status_code=400)
    except Exception:
        db.rollback()
        return _page(request, admin, error="err_import_failed", status_code=500)
    path.unlink(missing_ok=True)
    return render(
        request,
        "import_done.html",
        user=admin,
        result=result,
        warnings=result.warnings[:WARNING_LIMIT],
        more_warnings=max(0, len(result.warnings) - WARNING_LIMIT),
    )


@router.post("/cancel")
def cancel(
    request: Request,
    token: str = Form(""),
    csrf_token: str = Form(""),
    admin: User = Depends(require_role("admin")),
):
    verify_csrf(request, csrf_token)
    path = _stored_file(request, token)
    if path is not None:
        path.unlink(missing_ok=True)
    flash(request, "flash_import_cancelled")
    return RedirectResponse("/admin/data", status_code=303)
