from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_db, require_role, require_user
from ..i18n import translator
from ..models import SEXES, Family, FamilyChild, Person, User, sorted_events
from ..textutil import normalize_text
from ..tree import (
    MAX_GENERATIONS,
    MODES,
    build_ancestors,
    build_descendants,
    build_forest,
    clamp_generations,
    render_forest,
    render_svg,
)
from ..web import flash, get_lang, render, verify_csrf

router = APIRouter()

SEARCH_LIMIT = 500


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _form_data(given_names, surname, birth_surname, nickname, sex, notes) -> dict:
    return {
        "given_names": given_names.strip()[:200],
        "surname": surname.strip()[:200],
        "birth_surname": birth_surname.strip()[:200],
        "nickname": nickname.strip()[:120],
        "sex": sex,
        "notes": notes.strip(),
    }


def _form_error(form: dict) -> str | None:
    if not (form["given_names"] or form["surname"]):
        return "err_name_required"
    if form["sex"] not in SEXES:
        return "err_sex_invalid"
    return None


def _get_person(db: Session, person_id: int) -> Person:
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(404)
    return person


@router.get("/people")
def list_people(
    request: Request,
    q: str = "",
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    stmt = select(Person).options(selectinload(Person.events))
    for term in q.split()[:5]:
        stmt = stmt.where(Person.search_text.contains(normalize_text(term), autoescape=True))
    stmt = stmt.order_by(func.lower(Person.surname), func.lower(Person.given_names), Person.id)
    people = db.scalars(stmt.limit(SEARCH_LIMIT + 1)).all()
    truncated = len(people) > SEARCH_LIMIT
    return render(
        request, "people.html", user=user, people=people[:SEARCH_LIMIT], q=q, truncated=truncated
    )


@router.get("/people/new")
def new_person_form(request: Request, user: User = Depends(require_role("editor"))):
    return render(request, "person_form.html", user=user, person=None, form={"sex": "U"})


@router.post("/people/new")
def create_person(
    request: Request,
    given_names: str = Form(""),
    surname: str = Form(""),
    birth_surname: str = Form(""),
    nickname: str = Form(""),
    sex: str = Form("U"),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    form = _form_data(given_names, surname, birth_surname, nickname, sex, notes)
    error = _form_error(form)
    if error:
        return render(
            request, "person_form.html", status_code=400, user=user, person=None, form=form, error=error
        )
    person = Person(**form, updated_by_id=user.id)
    db.add(person)
    db.commit()
    flash(request, "flash_person_created")
    return _redirect(f"/people/{person.id}")


@router.get("/people/{person_id}")
def person_detail(
    request: Request,
    person_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    person = _get_person(db, person_id)
    unions = db.scalars(
        select(Family)
        .where(or_(Family.partner1_id == person_id, Family.partner2_id == person_id))
        .options(
            selectinload(Family.events),
            selectinload(Family.children).selectinload(FamilyChild.person).selectinload(Person.events),
        )
    ).all()
    return render(
        request,
        "person.html",
        user=user,
        person=person,
        events=sorted_events(person.events),
        photos=sorted(person.media, key=lambda m: m.id),
        unions=unions,
        sorted_events=sorted_events,
    )


@router.get("/tree")
def full_tree(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    trees, people_count, truncated = build_forest(db)
    unnamed = translator(get_lang(request))("unnamed")
    return render(
        request,
        "full_tree.html",
        user=user,
        people_count=people_count,
        lineages=len(trees),
        truncated=truncated,
        svg=render_forest(trees, unnamed) if trees else "",
    )


@router.get("/people/{person_id}/tree")
def person_tree(
    request: Request,
    person_id: int,
    mode: str = "ancestors",
    gen: str = "",
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    person = _get_person(db, person_id)
    if mode not in MODES:
        mode = "ancestors"
    generations = clamp_generations(mode, gen)
    if mode == "ancestors":
        tree = build_ancestors(person, generations)
    else:
        tree = build_descendants(db, person, generations)
    return render(
        request,
        "tree.html",
        user=user,
        person=person,
        mode=mode,
        generations=generations,
        max_generations=MAX_GENERATIONS[mode],
        has_relatives=bool(tree.root.kids),
        truncated=tree.truncated,
        svg=render_svg(tree, translator(get_lang(request))("unnamed")),
    )


@router.get("/people/{person_id}/edit")
def edit_person_form(
    request: Request,
    person_id: int,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    person = _get_person(db, person_id)
    form = {
        "given_names": person.given_names,
        "surname": person.surname,
        "birth_surname": person.birth_surname,
        "nickname": person.nickname,
        "sex": person.sex,
        "notes": person.notes,
    }
    return render(request, "person_form.html", user=user, person=person, form=form)


@router.post("/people/{person_id}/edit")
def update_person(
    request: Request,
    person_id: int,
    given_names: str = Form(""),
    surname: str = Form(""),
    birth_surname: str = Form(""),
    nickname: str = Form(""),
    sex: str = Form("U"),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    person = _get_person(db, person_id)
    form = _form_data(given_names, surname, birth_surname, nickname, sex, notes)
    error = _form_error(form)
    if error:
        return render(
            request, "person_form.html", status_code=400, user=user, person=person, form=form, error=error
        )
    for key, value in form.items():
        setattr(person, key, value)
    person.updated_by_id = user.id
    db.commit()
    flash(request, "flash_person_updated")
    return _redirect(f"/people/{person.id}")


@router.post("/people/{person_id}/delete")
def delete_person(
    request: Request,
    person_id: int,
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    db.delete(_get_person(db, person_id))
    db.commit()
    flash(request, "flash_person_deleted")
    return _redirect("/people")
