from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_db, require_role, require_user
from ..facts import FACT_FIELDS, apply_facts, clean_facts, facts_error, load_facts, summary
from ..i18n import translator
from ..models import LIFE_STATUSES, SEXES, Family, FamilyChild, Person, Place, User, sorted_events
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
CORE_FIELDS = ("given_names", "surname", "birth_surname", "nickname", "sex", "notes")


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


async def person_form(request: Request) -> dict:
    """Campos do formulário da pessoa, já limpos.

    Lê o corpo diretamente porque o FastAPI trata um campo vazio como em falta. Aqui interessa distinguir:
    campo vazio = limpar o valor; campo em falta (None) = não alterar os eventos correspondentes.
    """
    data = await request.form()

    def text(name: str, limit: int, default: str | None = "") -> str | None:
        value = data.get(name)
        return default if value is None else str(value).strip()[:limit]

    form = {
        "given_names": text("given_names", 200),
        "surname": text("surname", 200),
        "birth_surname": text("birth_surname", 200),
        "nickname": text("nickname", 120),
        "sex": str(data.get("sex") or "U"),
        "notes": text("notes", 100_000),
        "life_status": None if data.get("life_status") is None else str(data.get("life_status")),
    }
    form.update(clean_facts({name: data.get(name) for name in FACT_FIELDS}))
    return form


def _empty_form() -> dict:
    return {"sex": "U", "life_status": "unknown", **{field: "" for field in FACT_FIELDS}}


def _form_of(person: Person) -> dict:
    form = {field: getattr(person, field) for field in CORE_FIELDS}
    form["life_status"] = person.life_status
    form.update(load_facts(person))
    return form


def _display(form: dict) -> dict:
    """Valores para repor no formulário depois de um erro (campos em falta aparecem vazios)."""
    shown = {key: ("" if value is None else value) for key, value in form.items()}
    shown["life_status"] = form.get("life_status") or "unknown"
    return shown


def _form_error(form: dict) -> str | None:
    if not (form["given_names"] or form["surname"]):
        return "err_name_required"
    if form["sex"] not in SEXES:
        return "err_sex_invalid"
    return facts_error({field: form[field] for field in FACT_FIELDS}, form["life_status"])


def _save(db: Session, person: Person, form: dict, user: User) -> None:
    for field in CORE_FIELDS:
        setattr(person, field, form[field])
    person.updated_by_id = user.id
    apply_facts(db, person, {field: form[field] for field in FACT_FIELDS}, form["life_status"], user)


def _places(db: Session) -> list[str]:
    return list(db.scalars(select(Place.name).order_by(Place.name)))


def _form_page(request, db, user, person, form, error=None, status_code=200):
    return render(
        request,
        "person_form.html",
        status_code=status_code,
        user=user,
        person=person,
        form=_display(form),
        error=error,
        places=_places(db),
        life_statuses=LIFE_STATUSES,
    )


def _get_person(db: Session, person_id: int) -> Person:
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(404)
    return person


def _unions(db: Session, person_id: int) -> list[Family]:
    return list(
        db.scalars(
            select(Family)
            .where(or_(Family.partner1_id == person_id, Family.partner2_id == person_id))
            .options(
                selectinload(Family.events),
                selectinload(Family.children).selectinload(FamilyChild.person).selectinload(Person.events),
            )
        )
    )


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
def new_person_form(
    request: Request, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)
):
    return _form_page(request, db, user, None, _empty_form())


@router.post("/people/new")
def create_person(
    request: Request,
    form: dict = Depends(person_form),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    error = _form_error(form)
    if error:
        return _form_page(request, db, user, None, form, error, 400)
    person = Person()
    db.add(person)
    _save(db, person, form, user)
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
    return render(
        request,
        "person.html",
        user=user,
        person=person,
        facts=summary(person),
        events=sorted_events(person.events),
        photos=sorted(person.media, key=lambda m: m.id),
        unions=_unions(db, person_id),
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


def _panel(request, db, user, person, *, form=None, error=None, edit=False, saved=False, status_code=200):
    """Fragmento HTML do painel lateral das árvores (não é uma página completa)."""
    editor = user.has_role("editor")
    parent_families = [link.family for link in sorted(person.child_links, key=lambda c: c.family_id)]
    return render(
        request,
        "_panel.html",
        status_code=status_code,
        user=user,
        person=person,
        facts=summary(person),
        parent_families=parent_families,
        unions=_unions(db, person.id),
        photos=sorted(person.media, key=lambda m: m.id)[:4],
        form=_display(form) if form is not None else (_form_of(person) if editor else None),
        places=_places(db) if editor else [],
        life_statuses=LIFE_STATUSES,
        error=error,
        edit=edit and editor,
        saved=saved,
    )


@router.get("/people/{person_id}/panel")
def person_panel(
    request: Request,
    person_id: int,
    edit: str = "",
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    return _panel(request, db, user, _get_person(db, person_id), edit=edit == "1")


@router.post("/people/{person_id}/panel")
def update_person_from_panel(
    request: Request,
    person_id: int,
    form: dict = Depends(person_form),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    person = _get_person(db, person_id)
    error = _form_error(form)
    if error:
        return _panel(request, db, user, person, form=form, error=error, edit=True, status_code=400)
    _save(db, person, form, user)
    db.commit()
    return _panel(request, db, user, person, saved=True)


@router.get("/people/{person_id}/edit")
def edit_person_form(
    request: Request,
    person_id: int,
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    person = _get_person(db, person_id)
    return _form_page(request, db, user, person, _form_of(person))


@router.post("/people/{person_id}/edit")
def update_person(
    request: Request,
    person_id: int,
    form: dict = Depends(person_form),
    csrf_token: str = Form(""),
    user: User = Depends(require_role("editor")),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    person = _get_person(db, person_id)
    error = _form_error(form)
    if error:
        return _form_page(request, db, user, person, form, error, 400)
    _save(db, person, form, user)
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
