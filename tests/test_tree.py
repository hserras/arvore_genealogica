import pytest
from helpers import new_family, new_person

from app.tree import clamp_generations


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


def tree(client, person_id, **params):
    response = client.get(f"/people/{person_id}/tree", params=params)
    assert response.status_code == 200
    return response.text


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
    assert clamp_generations("ancestors", None) == 4
    assert clamp_generations("descendants", "") == 3
    assert clamp_generations("ancestors", "0") == 1
    assert clamp_generations("ancestors", "99") == 8
    assert clamp_generations("descendants", "99") == 6
    assert clamp_generations("ancestors", "x") == 4
