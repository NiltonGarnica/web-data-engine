"""Elimina ruido del arbol HTML y localiza el contenido principal.

Cada regla registra cuanto elimino, con muestras, y protege los elementos que contienen una
parte importante del texto o el titulo principal.
"""

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.parsers.html_parser import visible_text
from app.schemas.silver import AppliedRule, CleaningRules

MAX_SAMPLES = 5
SAMPLE_CHARS = 120

NAVIGATION = [
    "nav", '[role="navigation"]', '[role="menu"]', '[role="menubar"]', '[role="contentinfo"]',
    "body > footer", '[class~="breadcrumb"]', '[class~="breadcrumbs"]', '[class~="skip-link"]',
]  # fmt: skip
ADS = [
    "ins.adsbygoogle", '[id^="google_ads"]', '[id^="div-gpt-ad"]', "[data-ad-slot]",
    "[data-ad-client]", '[aria-label="advertisement" i]', 'iframe[src*="doubleclick"]',
    *(f'[class~="{c}"]' for c in ("ad", "ads", "advert", "advertisement", "ad-banner",
                                  "ad-container", "ad-slot", "publicidad")),
]  # fmt: skip
PERMALINKS = [".mw-editsection", "a.headerlink", "a.anchorjs-link", "a.hash-link"]
NON_CONTENT = ["template", "noscript", "svg", "head"]


def chars(node: LexborNode) -> int:
    return len(visible_text(node))


def _removal_targets(
    root: LexborNode, selectors: list[str], limit: float | None
) -> tuple[list[LexborNode], int]:
    """Decide antes de modificar el arbol y conserva solo los nodos mas externos."""
    matched: dict[int, LexborNode] = {}
    for selector in selectors:
        for node in root.css(selector):
            if node.mem_id != root.mem_id and node.tag not in {"html", "body"}:
                matched[node.mem_id] = node
    protected = 0
    if limit is not None:
        for key, node in list(matched.items()):
            if node.css_first("h1") is not None or chars(node) > limit:
                del matched[key]
                protected += 1

    def inside_another(node: LexborNode) -> bool:
        parent = node.parent
        while parent is not None:
            if parent.mem_id in matched:
                return True
            parent = parent.parent
        return False

    return [n for n in matched.values() if not inside_another(n)], protected


def _apply(root: LexborNode, rule: str, selectors: list[str], limit: float | None) -> AppliedRule:
    targets, protected = _removal_targets(root, selectors, limit)
    record = AppliedRule(rule=rule, removed=len(targets), protected=protected)
    for node in targets:
        text = visible_text(node)
        record.removed_chars += len(text)
        if text and len(record.samples) < MAX_SAMPLES:
            record.samples.append(" ".join(text.split())[:SAMPLE_CHARS])
    for node in targets:
        node.decompose()
    return record


def _non_link_chars(node: LexborNode) -> int:
    total = linked = 0
    stack = [(node, False)]
    while stack:
        current, in_link = stack.pop()
        if current.tag == "-text":
            size = len("".join((current.text(deep=False) or "").split()))
            total += size
            linked += size if in_link else 0
            continue
        in_link = in_link or current.tag == "a"
        stack.extend((child, in_link) for child in current.iter(include_text=True))
    return total - linked


def find_main(body: LexborNode) -> tuple[LexborNode, str]:
    """Marca semantica si cubre la mitad del texto sin enlaces; si no, descenso por densidad.

    El descenso entra en un hijo solo si conserva el 85 % del texto total sin enlaces.
    """
    total = _non_link_chars(body)
    if total == 0:
        return body, "body"
    h1 = body.css_first("h1")

    def keeps_title(node: LexborNode) -> bool:
        return h1 is None or node.css_first("h1") is not None

    for selector in ("main", '[role="main"]', "article"):
        nodes = body.css(selector)
        if len(nodes) == 1 and _non_link_chars(nodes[0]) >= 0.5 * total and keeps_title(nodes[0]):
            return nodes[0], f"semantic:{selector}"
    current = body
    while True:
        best = max(
            (c for c in current.iter() if c.tag in {"div", "section", "article", "main"}),
            key=_non_link_chars,
            default=None,
        )
        if best is None or _non_link_chars(best) < 0.85 * total or not keeps_title(best):
            break
        current = best
    return current, "body" if current.mem_id == body.mem_id else "density"


def clean(html: str, rules: CleaningRules) -> tuple[LexborNode | None, list[AppliedRule], str, int]:
    """Devuelve (contenido, reglas aplicadas, metodo, caracteres visibles originales)."""
    tree = LexborHTMLParser(html)
    applied: list[AppliedRule] = []
    root = tree.root
    if root is None or tree.body is None:
        return None, applied, "empty", 0
    comments = sum(1 for n in root.traverse(include_text=True) if n.tag == "-comment")
    # Se omiten al leer texto; aqui solo se deja constancia.
    applied.append(AppliedRule(rule="comments", removed=comments))
    for rule, selectors in (
        ("scripts", ["script"]),
        ("styles", ["style", 'link[rel="stylesheet"]']),
        ("non_content", NON_CONTENT),
    ):
        targets, _ = _removal_targets(root, selectors, None)
        for node in targets:
            node.decompose()
        applied.append(AppliedRule(rule=rule, removed=len(targets)))

    body = tree.body
    if body is None:
        return None, applied, "empty", 0
    original = chars(body)
    limit = original * rules.protect_ratio
    optional = [
        (rules.remove_navigation, "navigation", NAVIGATION),
        (rules.remove_ads, "ads", ADS),
        (rules.remove_permalinks, "permalinks", PERMALINKS),
        (rules.remove_hidden, "hidden", ["[hidden]"]),
        (bool(rules.extra_remove_selectors), "extra", rules.extra_remove_selectors),
    ]
    for enabled, rule, selectors in optional:
        if enabled:
            applied.append(_apply(body, rule, selectors, limit))
    if not rules.extract_main_content:
        return body, applied, "body", original
    before = chars(body)
    main, method = find_main(body)
    if main.mem_id != body.mem_id:
        applied.append(AppliedRule(rule="main_content", removed=1,
                                   removed_chars=max(before - chars(main), 0)))  # fmt: skip
    return main, applied, method, original
