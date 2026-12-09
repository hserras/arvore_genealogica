import re

import pytest
from helpers import csrf, new_family, new_person

from app import tree as tree_module


@pytest.fixture
def family_line(editor):
    """Avós -> pai (+ mãe) -> filho."""
    ids = {
        "grandfather": new_person(editor, "Avô", "Antunes", sex="M"),
        "grandmother": new_person(editor, "Avó", "Antunes", sex="F"),
        "father": new_person(editor, "Pai", "Antunes", sex="M"),
        "mother": new_person(editor, "Mãe", "Borges", sex="F"),
        "child": new_person(editor, "Filho", "Antunes", sex="M"),
    }
    new_family(
        editor,
        partner1=str(ids["grandmother"]),
        partner2=str(ids["grandfather"]),
        child=str(ids["father"]),
    )
    new_family(
        editor, partner1=str(ids["father"]), partner2=str(ids["mother"]), child=str(ids["child"])
    )
    return ids


def boxes(page: str) -> int:
    return page.count("<rect")


def test_full_tree_shows_each_person_once_with_spouses_beside(editor, family_line):
    page = editor.get("/tree").text
    assert boxes(page) == 3  # avô, pai, filho; avó e mãe aparecem como cônjuges
    for name in ("Avô Antunes", "Pai Antunes", "Filho Antunes"):
        assert name in page
    assert "⚭ Avó Antunes" in page and "⚭ Mãe Borges" in page
    assert "Pessoas: 5 · Linhagens: 1" in page
    assert f'href="/people/{family_line["child"]}"' in page


def test_full_tree_is_available_to_every_role_and_in_the_menu(client, viewer, editor, family_line):
    assert client.get("/tree").status_code == 303
    for user in (viewer, editor):
        response = user.get("/tree")
        assert response.status_code == 200
        assert 'href="/tree"' in response.text


def test_full_tree_when_empty(editor):
    page = editor.get("/tree").text
    assert "Ainda não há pessoas" in page and "<svg" not in page


def test_full_tree_separates_unrelated_lineages(editor, family_line):
    other_parent = new_person(editor, "Outra", "Pessoa", sex="F")
    other_child = new_person(editor, "Outro", "Filho")
    new_family(editor, partner1=str(other_parent), child=str(other_child))
    loner = new_person(editor, "Solitário", "Silva")

    page = editor.get("/tree").text
    assert "Linhagens: 3" in page
    assert boxes(page) == 3 + 2 + 1
    assert "Solitário Silva" in page and f'href="/people/{loner}"' in page


def test_spouse_from_outside_keeps_children_of_other_union(editor):
    root = new_person(editor, "Raiz", "Alfa", sex="M")
    descendant = new_person(editor, "Descendente", "Alfa", sex="M")
    outsider = new_person(editor, "Forasteira", "Beta", sex="F")
    previous = new_person(editor, "Anterior", "Gama", sex="M")
    stepchild = new_person(editor, "Enteado", "Gama")
    new_family(editor, partner1=str(root), child=str(descendant))
    new_family(editor, partner1=str(descendant), partner2=str(outsider))
    new_family(editor, partner1=str(outsider), partner2=str(previous), child=str(stepchild))

    page = editor.get("/tree").text
    assert "Enteado Gama" in page  # não se perde por a mãe ter sido mostrada só como cônjuge
    assert "Linhagens: 2" in page
    assert boxes(page) == 4  # raiz, descendente, forasteira, enteado
    assert page.count("Enteado Gama") == 2  # título + texto, mas só uma caixa


def test_child_of_two_parent_families_appears_once(editor):
    biological = new_person(editor, "Biologico", "Silva", sex="M")
    adoptive = new_person(editor, "Adotivo", "Costa", sex="M")
    child = new_person(editor, "Filha", "Silva")
    new_family(editor, partner1=str(biological), child=str(child), relation="biological")
    new_family(editor, partner1=str(adoptive), child=str(child), relation="adopted")

    page = editor.get("/tree").text
    assert page.count('<a href="/people/%d"' % child) == 1


def test_full_tree_escapes_names(editor):
    new_person(editor, "<script>alert(1)</script>", "Silva")
    page = editor.get("/tree").text
    assert "<script>alert(1)" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt; Silva" in page


def test_full_tree_is_cut_when_too_large(editor, family_line, monkeypatch):
    monkeypatch.setattr(tree_module, "MAX_FOREST_NODES", 2)
    page = editor.get("/tree").text
    assert "foi cortada" in page and boxes(page) <= 2


def test_full_tree_does_not_query_per_person(editor, app):
    from sqlalchemy import event

    for i in range(15):
        parent = new_person(editor, f"Pai{i}", "Teste")
        child = new_person(editor, f"Filho{i}", "Teste")
        new_family(editor, partner1=str(parent), child=str(child))

    statements = []
    engine = app.state.db.engine
    listener = lambda conn, cursor, statement, *args: statements.append(statement)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert editor.get("/tree").status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert len(statements) < 25


def tree(client, person_id, **params):
    response = client.get(f"/people/{person_id}/tree", params=params)
    assert response.status_code == 200
    return response.text


def positions(page: str) -> dict[str, tuple[int, int]]:
    """Nome -> (x, y) do canto superior esquerdo de cada caixa no SVG."""
    found = re.findall(r'<title>([^<]+)</title><rect x="(\d+)" y="(\d+)"', page)
    return {name: (int(x), int(y)) for name, x, y in found}


def test_trees_are_vertical_with_older_generations_on_top(editor, family_line):
    descendants = positions(tree(editor, family_line["grandfather"], mode="descendants", gen=3))
    assert descendants["Avô Antunes"][1] < descendants["Pai Antunes"][1] < descendants["Filho Antunes"][1]
    assert descendants["Avô Antunes"][0] == descendants["Pai Antunes"][0]  # cadeia sem irmãos: mesma coluna

    ancestors = positions(tree(editor, family_line["child"], mode="ancestors", gen=3))
    assert ancestors["Avô Antunes"][1] < ancestors["Pai Antunes"][1] < ancestors["Filho Antunes"][1]

    full = positions(editor.get("/tree").text)
    assert full["Avô Antunes"][1] < full["Pai Antunes"][1] < full["Filho Antunes"][1]


def test_siblings_share_a_row_and_parents_are_centred_over_them(editor):
    parent = new_person(editor, "Pai", "Silva", sex="M")
    first = new_person(editor, "Primeiro", "Silva")
    second = new_person(editor, "Segundo", "Silva")
    family = new_family(editor, partner1=str(parent), child=str(first))
    editor.post(
        f"/families/{family}/children",
        data={"person_id": str(second), "relation": "biological", "csrf_token": csrf(editor, "/")},
    )

    boxes_ = positions(tree(editor, parent, mode="descendants", gen=2))
    assert boxes_["Primeiro Silva"][1] == boxes_["Segundo Silva"][1] > boxes_["Pai Silva"][1]
    assert boxes_["Primeiro Silva"][0] < boxes_["Segundo Silva"][0]
    middle = (boxes_["Primeiro Silva"][0] + boxes_["Segundo Silva"][0]) / 2
    assert abs(boxes_["Pai Silva"][0] - middle) <= 1


def test_boxes_in_the_same_generation_line_up_across_lineages(editor, family_line):
    other_parent = new_person(editor, "Outra", "Pessoa", sex="F")
    other_child = new_person(editor, "Outro", "Filho")
    new_family(editor, partner1=str(other_parent), child=str(other_child))
    full = positions(editor.get("/tree").text)
    assert full["Avô Antunes"][1] == full["Outra Pessoa"][1]
    assert full["Pai Antunes"][1] == full["Outro Filho"][1]
    assert full["Outra Pessoa"][0] > full["Filho Antunes"][0]  # linhagens lado a lado, sem sobreposição


def test_ancestors_tree(editor, family_line):
    page = tree(editor, family_line["child"], mode="ancestors", gen=2)
    for name in ("Filho Antunes", "Pai Antunes", "Mãe Borges", "Avô Antunes", "Avó Antunes"):
        assert name in page
    assert f"/people/{family_line['father']}/tree?mode=ancestors&amp;gen=2" in page

    shallow = tree(editor, family_line["child"], mode="ancestors", gen=1)
    assert "Pai Antunes" in shallow and "Avô Antunes" not in shallow


def test_ancestors_put_father_before_mother(editor, family_line):
    page = tree(editor, family_line["child"], mode="ancestors", gen=1)
    assert page.index("Pai Antunes") < page.index("Mãe Borges")


def test_descendants_tree_shows_partners(editor, family_line):
    page = tree(editor, family_line["grandfather"], mode="descendants", gen=2)
    assert "Pai Antunes" in page and "Filho Antunes" in page
    assert "⚭ Avó Antunes" in page and "⚭ Mãe Borges" in page

    shallow = tree(editor, family_line["grandfather"], mode="descendants", gen=1)
    assert "Pai Antunes" in shallow and "Filho Antunes" not in shallow


def test_person_without_relatives_still_renders(editor):
    pid = new_person(editor, "Sozinho", "Silva")
    page = tree(editor, pid)
    assert "Sozinho Silva" in page and "<svg" in page


def test_tree_prefers_biological_parents(editor):
    child = new_person(editor, "Filha", "Silva")
    adoptive = new_person(editor, "Adotivo", "Costa")
    biological = new_person(editor, "Biologico", "Silva")
    new_family(editor, partner1=str(adoptive), child=str(child), relation="adopted")
    new_family(editor, partner1=str(biological), child=str(child), relation="biological")
    page = tree(editor, child, mode="ancestors", gen=1)
    assert "Biologico Silva" in page and "Adotivo Costa" not in page


def test_tree_escapes_names(editor):
    pid = new_person(editor, "<script>alert(1)</script>", "Silva")
    page = tree(editor, pid)
    assert "<script>alert(1)" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt; Silva" in page


def test_tree_is_readable_by_viewers_only_when_logged_in(client, viewer, family_line):
    assert client.get(f"/people/{family_line['child']}/tree").status_code == 303
    assert viewer.get(f"/people/{family_line['child']}/tree").status_code == 200
    assert "/tree?mode=ancestors" in viewer.get(f"/people/{family_line['child']}").text


def test_tree_tolerates_bad_parameters(editor, family_line):
    child = family_line["child"]
    assert editor.get(f"/people/{child}/tree", params={"mode": "sideways", "gen": "abc"}).status_code == 200
    assert editor.get(f"/people/{child}/tree", params={"gen": "9999"}).status_code == 200
    assert editor.get("/people/999/tree").status_code == 404


def test_clamp_generations():
    clamp_generations = tree_module.clamp_generations
    assert clamp_generations("ancestors", None) == 4
    assert clamp_generations("descendants", "") == 3
    assert clamp_generations("ancestors", "0") == 1
    assert clamp_generations("ancestors", "99") == 8
    assert clamp_generations("descendants", "99") == 6
    assert clamp_generations("ancestors", "x") == 4
