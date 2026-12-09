from collections import defaultdict
from dataclasses import dataclass, field

from markupsafe import Markup, escape
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .genealogy import birth_sort_key, unions_of
from .models import Family, Person

MODES = ("ancestors", "descendants")
MAX_GENERATIONS = {"ancestors": 8, "descendants": 6}
DEFAULT_GENERATIONS = {"ancestors": 4, "descendants": 3}
MAX_NODES = 300
MAX_FOREST_NODES = 3000
TREE_GAP_ROWS = 0.7

BOX_W, BOX_H = 210, 46
H_GAP, V_GAP, MARGIN = 56, 14, 16
_SEX_ORDER = {"M": 0, "U": 1, "F": 2}


@dataclass
class Node:
    person: Person
    gen: int
    row: float = 0.0
    kids: list["Node"] = field(default_factory=list)
    partners: str = ""


@dataclass
class Tree:
    root: Node
    mode: str
    generations: int
    truncated: bool = False


def clamp_generations(mode: str, raw: str | None) -> int:
    try:
        value = int(raw) if raw else DEFAULT_GENERATIONS[mode]
    except ValueError:
        value = DEFAULT_GENERATIONS[mode]
    return max(1, min(value, MAX_GENERATIONS[mode]))


def parents_of(person: Person) -> list[Person]:
    """Pais da família preferida (biológica primeiro); o pai (M) antes da mãe (F)."""
    links = sorted(person.child_links, key=lambda link: (link.relation != "biological", link.family_id))
    if not links:
        return []
    family = links[0].family
    parents = [p for p in (family.partner1, family.partner2) if p is not None]
    return sorted(parents, key=lambda p: _SEX_ORDER.get(p.sex, 1))


def build_ancestors(person: Person, generations: int) -> Tree:
    def grow(current: Person, gen: int, path: frozenset[int]) -> Node:
        node = Node(current, gen)
        if gen < generations:
            node.kids = [
                grow(parent, gen + 1, path | {current.id})
                for parent in parents_of(current)
                if parent.id not in path
            ]
        return node

    return Tree(grow(person, 0, frozenset()), "ancestors", generations)


def build_descendants(db: Session, person: Person, generations: int) -> Tree:
    state = {"count": 0, "truncated": False}

    def grow(current: Person, gen: int, path: frozenset[int]) -> Node:
        state["count"] += 1
        node = Node(current, gen)
        unions = unions_of(db, current)
        names = []
        for family in unions:
            other = family.partner2 if family.partner1_id == current.id else family.partner1
            if other is not None and other.display_name:
                names.append(other.display_name)
        node.partners = ", ".join(names)
        if gen >= generations:
            return node
        for family in unions:
            for link in sorted(family.children, key=lambda c: (birth_sort_key(c.person), c.person_id)):
                if link.person_id in path:
                    continue
                if state["count"] >= MAX_NODES:
                    state["truncated"] = True
                    return node
                node.kids.append(grow(link.person, gen + 1, path | {current.id}))
        return node

    root = grow(person, 0, frozenset())
    return Tree(root, "descendants", generations, truncated=state["truncated"])


def _assign_rows(node: Node, counter: list[float]) -> None:
    if not node.kids:
        node.row = counter[0]
        counter[0] += 1
        return
    for kid in node.kids:
        _assign_rows(kid, counter)
    node.row = (node.kids[0].row + node.kids[-1].row) / 2


def _flatten(node: Node) -> list[Node]:
    result = [node]
    for kid in node.kids:
        result.extend(_flatten(kid))
    return result


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _x(node: Node) -> float:
    return MARGIN + node.gen * (BOX_W + H_GAP)


def _y(node: Node) -> float:
    return MARGIN + node.row * (BOX_H + V_GAP)


def _draw(trees: list[Tree], unnamed: str, href_for, highlight_roots: bool) -> Markup:
    """Desenha uma ou mais árvores em SVG (raízes à esquerda, gerações seguintes à direita)."""
    counter = [0.0]
    nodes: list[Node] = []
    for index, tree in enumerate(trees):
        if index:
            counter[0] += TREE_GAP_ROWS
        _assign_rows(tree.root, counter)
        nodes.extend(_flatten(tree.root))
    roots = {id(tree.root) for tree in trees}
    max_gen = max(n.gen for n in nodes)
    width = MARGIN * 2 + (max_gen + 1) * BOX_W + max_gen * H_GAP
    height = MARGIN * 2 + counter[0] * BOX_H + (counter[0] - 1) * V_GAP

    parts = [
        f'<svg class="tree" xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" '
        f'height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}">'
    ]
    for node in nodes:
        for kid in node.kids:
            x1, y1 = _x(node) + BOX_W, _y(node) + BOX_H / 2
            x2, y2 = _x(kid), _y(kid) + BOX_H / 2
            mid = x1 + H_GAP / 2
            parts.append(f'<path class="edge" d="M{x1:.0f} {y1:.0f}H{mid:.0f}V{y2:.0f}H{x2:.0f}"/>')

    for node in nodes:
        person = node.person
        name = person.display_name or unnamed
        sub = person.life_years
        if node.partners:
            sub = f"{sub} · ⚭ {node.partners}" if sub else f"⚭ {node.partners}"
        classes = f"node sex-{escape(person.sex)}"
        if highlight_roots and id(node) in roots:
            classes += " root"
        x, y = _x(node), _y(node)
        parts.append(
            f'<a href="{href_for(person)}"><g class="{classes}">'
            f"<title>{escape(name)}</title>"
            f'<rect x="{x:.0f}" y="{y:.0f}" width="{BOX_W}" height="{BOX_H}" rx="6"/>'
            f'<text class="name" x="{x + 8:.0f}" y="{y + 19:.0f}">{escape(_clip(name, 28))}</text>'
            f'<text class="sub" x="{x + 8:.0f}" y="{y + 36:.0f}">{escape(_clip(sub, 34))}</text>'
            "</g></a>"
        )
    parts.append("</svg>")
    return Markup("".join(parts))


def render_svg(tree: Tree, unnamed: str) -> Markup:
    """Árvore centrada numa pessoa; clicar numa caixa recentra a árvore nessa pessoa."""
    return _draw(
        [tree],
        unnamed,
        lambda person: f"/people/{person.id}/tree?mode={tree.mode}&amp;gen={tree.generations}",
        highlight_roots=True,
    )


def render_forest(trees: list[Tree], unnamed: str) -> Markup:
    """Todas as linhagens; clicar numa caixa abre a ficha da pessoa."""
    return _draw(trees, unnamed, lambda person: f"/people/{person.id}", highlight_roots=False)


def build_forest(db: Session, max_nodes: int | None = None) -> tuple[list[Tree], int, bool]:
    """Árvore completa: devolve (linhagens, número de pessoas, cortada?).

    Cada pessoa aparece no máximo uma vez como caixa. Quem casou com alguém da família aparece junto do
    cônjuge (⚭); só ganha caixa própria se tiver filhos que ainda não estejam no desenho.
    """
    limit = max_nodes or MAX_FOREST_NODES
    people = {p.id: p for p in db.scalars(select(Person).options(selectinload(Person.events)))}
    families = db.scalars(select(Family).options(selectinload(Family.children))).all()
    has_parents = {link.person_id for family in families for link in family.children}
    unions: dict[int, list[Family]] = defaultdict(list)
    for family in families:
        for pid in (family.partner1_id, family.partner2_id):
            if pid in people:
                unions[pid].append(family)

    kids_cache: dict[int, list[int]] = {}

    def kids(pid: int) -> list[int]:
        if pid not in kids_cache:
            ordered: list[int] = []
            for family in unions[pid]:
                links = sorted(
                    (c for c in family.children if c.person_id in people),
                    key=lambda c: (birth_sort_key(people[c.person_id]), c.person_id),
                )
                ordered.extend(c.person_id for c in links if c.person_id not in ordered)
            kids_cache[pid] = ordered
        return kids_cache[pid]

    sizes: dict[int, int] = {}

    def descendants(pid: int, path: frozenset[int] = frozenset()) -> int:
        if pid in sizes:
            return sizes[pid]
        if pid in path:
            return 0
        sizes[pid] = 1 + sum(descendants(k, path | {pid}) for k in kids(pid))
        return sizes[pid]

    order = sorted(people, key=lambda pid: (-descendants(pid), birth_sort_key(people[pid]), pid))
    placed: set[int] = set()
    covered: set[int] = set()  # pessoas já mostradas como cônjuge de alguém
    state = {"total": 0, "truncated": False}

    def grow(pid: int, gen: int, path: frozenset[int]) -> Node:
        placed.add(pid)
        state["total"] += 1
        node = Node(people[pid], gen)
        names: list[str] = []
        for family in unions[pid]:
            other_id = family.partner2_id if family.partner1_id == pid else family.partner1_id
            other = people.get(other_id)
            if other is not None:
                covered.add(other_id)
                if other.display_name:
                    names.append(other.display_name)
        node.partners = ", ".join(dict.fromkeys(names))
        for kid in kids(pid):
            if kid in placed or kid in path:
                continue
            if state["total"] >= limit:
                state["truncated"] = True
                break
            node.kids.append(grow(kid, gen + 1, path | {pid}))
        return node

    def needs_node(pid: int) -> bool:
        if pid in placed:
            return False
        return pid not in covered or any(kid not in placed for kid in kids(pid))

    trees: list[Tree] = []
    while not state["truncated"]:
        pool = [pid for pid in order if needs_node(pid)]
        if not pool:
            break
        start = next((pid for pid in pool if pid not in has_parents), pool[0])
        trees.append(Tree(grow(start, 0, frozenset()), "descendants", 0))
    return trees, len(people), state["truncated"]
