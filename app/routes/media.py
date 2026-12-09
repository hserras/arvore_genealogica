import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, require_role, require_user
from ..genealogy import people_options
from ..images import InvalidImage, delete_files, media_path, process_image, save_files, thumb_path
from ..models import Media, Person, User
from ..web import flash, render, verify_csrf

router = APIRouter()

GALLERY_LIMIT = 120
CACHE = {"Cache-Control": "private, max-age=86400"}


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _get_media(db: Session, media_id: int) -> Media:
    media = db.get(Media, media_id)
    if media is None:
        raise HTTPException(404)
    return media


def _clean_name(name: str) -> str:
    return re.sub(r"[\x00-\x1f]", "", Path(name or "").name)[:255]


@router.get("/media")
def gallery(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    items = db.scalars(select(Media).order_by(Media.id.desc()).limit(GALLERY_LIMIT)).all()
    return render(request, "media_gallery.html", user=user, items=items)


@router.post("/people/{person_id}/media")
def upload_media(
    request: Request,
    person_id: int,
    file: UploadFile | None = File(None),
    caption: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(404)
    back = _redirect(f"/people/{person_id}")
    if file is None or not file.filename:
        flash(request, "err_media_missing", "error")
        return back

    settings = request.app.state.settings
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        flash(request, "err_media_too_large", "error")
        return back
    try:
        processed = process_image(data)
    except InvalidImage:
        flash(request, "err_media_invalid", "error")
        return back

    stored_name = f"{uuid.uuid4().hex}.{processed.ext}"
    save_files(settings.media_dir, stored_name, data, processed.thumbnail)
    media = Media(
        stored_name=stored_name,
        original_name=_clean_name(file.filename),
        mime=processed.mime,
        size=len(data),
        width=processed.width,
        height=processed.height,
        caption=caption.strip()[:500],
        updated_by_id=user.id,
    )
    media.people.append(person)
    db.add(media)
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_files(settings.media_dir, stored_name)
        raise
    flash(request, "flash_media_added")
    return back


@router.get("/media/{media_id}")
def media_detail(
    request: Request,
    media_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    media = _get_media(db, media_id)
    context = {}
    if user.has_role("editor"):
        tagged = {p.id for p in media.people}
        context["candidates"] = [p for p in people_options(db) if p.id not in tagged]
    return render(
        request,
        "media.html",
        user=user,
        media=media,
        people=sorted(media.people, key=lambda p: (p.surname.lower(), p.given_names.lower(), p.id)),
        kilobytes=round(media.size / 1024),
        **context,
    )


def _file_response(request: Request, db: Session, media_id: int, thumbnail: bool) -> FileResponse:
    media = _get_media(db, media_id)
    media_dir = request.app.state.settings.media_dir
    if thumbnail:
        path, mime = thumb_path(media_dir, media.stored_name), "image/jpeg"
    else:
        path, mime = media_path(media_dir, media.stored_name), media.mime
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type=mime, headers=CACHE)


@router.get("/media/{media_id}/file")
def media_file(
    request: Request,
    media_id: int,
    _user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    return _file_response(request, db, media_id, thumbnail=False)


@router.get("/media/{media_id}/thumb")
def media_thumb(
    request: Request,
    media_id: int,
    _user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    return _file_response(request, db, media_id, thumbnail=True)


@router.post("/media/{media_id}/update")
def update_media(
    request: Request,
    media_id: int,
    caption: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    media = _get_media(db, media_id)
    media.caption = caption.strip()[:500]
    media.updated_by_id = user.id
    db.commit()
    flash(request, "flash_media_updated")
    return _redirect(f"/media/{media_id}")


@router.post("/media/{media_id}/people")
def tag_person(
    request: Request,
    media_id: int,
    person_id: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    media = _get_media(db, media_id)
    person = db.get(Person, int(person_id)) if person_id.strip().isdigit() else None
    if person is None:
        flash(request, "err_person_not_found", "error")
    elif person not in media.people:
        media.people.append(person)
        media.updated_by_id = user.id
        db.commit()
        flash(request, "flash_media_tagged")
    return _redirect(f"/media/{media_id}")


@router.post("/media/{media_id}/people/{person_id}/remove")
def untag_person(
    request: Request,
    media_id: int,
    person_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    media = _get_media(db, media_id)
    media.people = [p for p in media.people if p.id != person_id]
    media.updated_by_id = user.id
    db.commit()
    flash(request, "flash_media_untagged")
    return _redirect(f"/media/{media_id}")


@router.post("/media/{media_id}/delete")
def delete_media(
    request: Request,
    media_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    media = _get_media(db, media_id)
    stored_name = media.stored_name
    db.delete(media)
    db.commit()
    delete_files(request.app.state.settings.media_dir, stored_name)
    flash(request, "flash_media_deleted")
    return _redirect("/media")
