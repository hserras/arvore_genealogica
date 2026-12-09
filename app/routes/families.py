from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_db, require_role, require_user
from ..genealogy import check_links, people_options
from ..models import RELATIONS, UNION_TYPES, Family, FamilyChild, Person, User, sorted_events
from ..web import flash, render, verify_csrf

router = APIRouter(prefix="/families")


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _opt_id(value: str) -> int | None:
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


def _get_family(db: Session, family_id: int) -> Family:
    family = db.scalar(
        select(Family)
        .where(Family.id == family_id)
        .options(
            selectinload(Family.events),
            selectinload(Family.children).selectinload(FamilyChild.person).selectinload(Person.events),
        )
    )
    if family is None:
        raise HTTPException(404)
    return family


def _partner_ids(partner1: str, partner2: str) -> list[int]:
    return [pid for pid in (_opt_id(partner1), _opt_id(partner2)) if pid is not None]


def _create_page(request, db, user, form, error=None, status_code=200):
    return render(
        request,
        "family_new.html",
        status_code=status_code,
        user=user,
        form=form,
        error=error,
        people=people_options(db),
        union_types=UNION_TYPES,
        relations=RELATIONS,
    )


@router.get("/new")
def new_family_form(
    request: Request,
    partner1: str = "",
    child: str = "",
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    form = {
        "partner1": partner1,
        "partner2": "",
        "union_type": "unknown",
        "child": child,
        "relation": "biological",
    }
    return _create_page(request, db, user, form)


@router.post("/new")
def create_family(
    request: Request,
    partner1: str = Form(""),
    partner2: str = Form(""),
    union_type: str = Form("unknown"),
    child: str = Form(""),
    relation: str = Form("biological"),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    form = {
        "partner1": partner1,
        "partner2": partner2,
        "union_type": union_type,
        "child": child,
        "relation": relation,
    }
    partners = _partner_ids(partner1, partner2)
    child_id = _opt_id(child)
    children = [child_id] if child_id is not None else []

    if union_type not in UNION_TYPES:
        error = "err_union_type"
    elif relation not in RELATIONS:
        error = "err_relation_invalid"
    else:
        error = check_links(db, partners, children)
    if error:
        return _create_page(request, db, user, form, error=error, status_code=400)

    family = Family(
        partner1_id=partners[0],
        partner2_id=partners[1] if len(partners) > 1 else None,
        union_type=union_type,
        updated_by_id=user.id,
    )
    if child_id is not None:
        family.children.append(FamilyChild(person_id=child_id, relation=relation))
    db.add(family)
    db.commit()
    flash(request, "flash_family_created")
    return _redirect(f"/families/{family.id}")


def _birth_key(link: FamilyChild) -> tuple[int, int]:
    keys = [e.sort_key for e in link.person.events if e.type == "birth" and e.sort_key]
    return (min(keys, default=10**9), link.person_id)


@router.get("/{family_id}")
def family_detail(
    request: Request,
    family_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    family = _get_family(db, family_id)
    context = {}
    if user.has_role("editor"):
        people = people_options(db)
        taken = {family.partner1_id, family.partner2_id} | {c.person_id for c in family.children}
        context = {
            "people": people,
            "candidates": [p for p in people if p.id not in taken],
            "union_types": UNION_TYPES,
            "relations": RELATIONS,
        }
    return render(
        request,
        "family.html",
        user=user,
        family=family,
        events=sorted_events(family.events),
        children=sorted(family.children, key=_birth_key),
        **context,
    )


@router.post("/{family_id}/update")
def update_family(
    request: Request,
    family_id: int,
    partner1: str = Form(""),
    partner2: str = Form(""),
    union_type: str = Form("unknown"),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    family = _get_family(db, family_id)
    partners = _partner_ids(partner1, partner2)
    if union_type not in UNION_TYPES:
        error = "err_union_type"
    else:
        error = check_links(db, partners, [c.person_id for c in family.children])
    if error:
        flash(request, error, "error")
        return _redirect(f"/families/{family_id}")
    family.partner1_id = partners[0]
    family.partner2_id = partners[1] if len(partners) > 1 else None
    family.union_type = union_type
    family.notes = notes.strip()
    family.updated_by_id = user.id
    db.commit()
    flash(request, "flash_family_updated")
    return _redirect(f"/families/{family_id}")


@router.post("/{family_id}/children")
def add_child(
    request: Request,
    family_id: int,
    person_id: str = Form(""),
    relation: str = Form("biological"),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    family = _get_family(db, family_id)
    child_id = _opt_id(person_id)
    partners = [pid for pid in (family.partner1_id, family.partner2_id) if pid is not None]
    if relation not in RELATIONS:
        error = "err_relation_invalid"
    elif child_id is None:
        error = "err_person_not_found"
    elif any(c.person_id == child_id for c in family.children):
        error = "err_child_exists"
    else:
        error = check_links(db, partners, [child_id])
    if error:
        flash(request, error, "error")
    else:
        family.children.append(FamilyChild(person_id=child_id, relation=relation))
        family.updated_by_id = user.id
        db.commit()
        flash(request, "flash_child_added")
    return _redirect(f"/families/{family_id}")


@router.post("/{family_id}/children/{person_id}/remove")
def remove_child(
    request: Request,
    family_id: int,
    person_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    link = db.get(FamilyChild, (family_id, person_id))
    if link is None:
        raise HTTPException(404)
    db.delete(link)
    db.commit()
    flash(request, "flash_child_removed")
    return _redirect(f"/families/{family_id}")


@router.post("/{family_id}/delete")
def delete_family(
    request: Request,
    family_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    db.delete(_get_family(db, family_id))
    db.commit()
    flash(request, "flash_family_deleted")
    return _redirect("/people")
