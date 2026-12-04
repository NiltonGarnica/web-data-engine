import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.algorithms.hashing import text_fingerprint
from app.algorithms.jaccard import jaccard, shingles, upper_bound
from app.preprocessing.chunker import segment
from app.preprocessing.cleaner import clean
from app.preprocessing.deduplicator import remove_repeated_blocks
from app.preprocessing.normalizer import (
    convert_rows,
    convert_value,
    normalize_heading_levels,
    normalize_text,
    parse_datetime,
    strip_tracking,
)
from app.preprocessing.quality_analyzer import WEIGHTS, analyze
from app.schemas.silver import Block, CleaningRules

LONG = "Este es el contenido principal del articulo y debe conservarse siempre. " * 10


def run(html, **rules):
    config = CleaningRules(**rules)
    root, applied, method, _ = clean(html, config)
    blocks = segment(root, config) if root is not None else []
    return blocks, {a.rule: a for a in applied}, method


def text(blocks):
    return "\n".join(b.text for b in blocks)


def test_elimina_ruido_y_lo_registra():
    blocks, applied, _ = run(f"""<body><!-- nota --><script>x()</script><style>a</style>
      <nav><a href=/>Inicio</a></nav><div class="ad">Compre ya</div><h1>T</h1>
      <p>{LONG}</p></body>""")
    result = text(blocks)
    for noise in ("nota", "x()", "Inicio", "Compre ya"):
        assert noise not in result
    assert LONG.strip() in result
    assert applied["comments"].removed == 1 and applied["scripts"].removed == 1
    assert applied["navigation"].samples == ["Inicio"]
    assert applied["ads"].removed_chars == len("Compre ya")


def test_reglas_desactivables():
    html = f"<nav>menu</nav><div class=ad>aviso</div><p>{LONG}</p>"
    blocks, applied, _ = run(
        html, remove_navigation=False, remove_ads=False, extract_main_content=False
    )
    assert "menu" in text(blocks) and "aviso" in text(blocks)
    assert "navigation" not in applied


def test_no_confunde_clases_parecidas_con_publicidad():
    blocks, _, _ = run(f"<h1>x</h1><p class='loading header-adjust'>Cargas</p><p>{LONG}</p>")
    assert "Cargas" in text(blocks)


def test_protege_contenido_relevante():
    blocks, applied, _ = run(f"<nav><h1>Titulo</h1></nav><div class='ad'>{LONG}</div><p>x</p>")
    assert "Titulo" in text(blocks) and LONG.strip() in text(blocks)
    assert applied["ads"].protected == 1 and applied["navigation"].protected == 1


def test_eliminacion_anidada_no_falla():
    nested = "<nav>" * 20 + "a" + "</nav>" * 20
    blocks, applied, _ = run(f"{nested}<p>{LONG}</p>")
    assert applied["navigation"].removed == 1 and text(blocks) == LONG.strip()


def test_ocultos_solo_si_se_pide():
    html = f"<p>{LONG}</p><p hidden>oculto</p>"
    assert "oculto" in text(run(html)[0])
    assert "oculto" not in text(run(html, remove_hidden=True)[0])


def test_selector_adicional_y_validacion():
    blocks, applied, _ = run(f"<p>{LONG}</p><p class=x>fuera</p>", extra_remove_selectors=[".x"])
    assert "fuera" not in text(blocks) and applied["extra"].removed == 1
    for bad in ("", "a" * 300, "p[["):
        with pytest.raises(ValidationError):
            CleaningRules(extra_remove_selectors=[bad])
    with pytest.raises(ValidationError):
        CleaningRules(regla_inexistente=True)


def test_contenido_principal_semantico_y_por_densidad():
    links = "".join(f"<a href=/{i}>enlace {i}</a> " for i in range(30))
    _, _, method = run(f"<div>{links}</div><main><h1>T</h1><p>{LONG}</p></main>")
    assert method == "semantic:main"
    blocks, _, method = run(f"<div>{links}</div><div><div><h1>T</h1><p>{LONG}</p></div></div>")
    assert method == "density" and "enlace 3" not in text(blocks)


def test_no_descarta_contenido_repartido():
    blocks, _, method = run(f"<div>A{LONG}</div><div>B{LONG}</div>")
    assert method == "body" and "A" + LONG[:20] in text(blocks) and "B" + LONG[:20] in text(blocks)


def test_bloques_con_jerarquia():
    blocks, _, _ = run("""<body><h2>Uno</h2><p>a <b>b</b> c</p><h4>Dos</h4><ul><li>i<ul><li>j</li>
      </ul></li></ul><blockquote><p>cita</p></blockquote><pre>x\n  y</pre><h2>Tres</h2>suelto""")
    got = [(b.kind, b.text, b.heading_path) for b in blocks]
    assert got == [
        ("heading", "Uno", []),
        ("paragraph", "a b c", ["Uno"]),
        ("heading", "Dos", ["Uno"]),
        ("list_item", "i", ["Uno", "Dos"]),
        ("list_item", "j", ["Uno", "Dos"]),
        ("quote", "cita", ["Uno", "Dos"]),
        ("code", "x\n  y", ["Uno", "Dos"]),
        ("heading", "Tres", []),
        ("paragraph", "suelto", ["Tres"]),
    ]
    assert [(b.level, b.original_level) for b in blocks if b.kind == "heading"] == [
        (1, 2), (2, 4), (1, 2),
    ]  # fmt: skip
    assert [b.position for b in blocks] == list(range(len(blocks)))


def test_tabla_tipada():
    blocks, _, _ = run("""<table><tr><th>n<th>f<th>t<th>v</tr><tr><td>1<td>2024-01-31<td>a<td>-</tr>
      <tr><td>2.5<td>n/a<td>007<td></tr></table>""")
    table = blocks[0]
    assert table.table_rows == [[1, "2024-01-31", "a", None], [2.5, None, "007", None]]
    assert table.table_column_types == ["number", "date", "text", "empty"]
    assert Block.model_validate_json(table.model_dump_json()) == table


def test_tabla_de_maquetacion_se_recorre():
    blocks, _, _ = run("<table><tr><td><h2>T</h2><p>hola</p></td></tr></table>")
    assert [b.kind for b in blocks] == ["heading", "paragraph"]


@pytest.mark.parametrize(
    "value,expected",
    [("12", 12), ("-3.5", -3.5), ("1,234.50", 1234.5), ("1.234,5", 1234.5), ("1,234", "1,234"),
     ("1.234", 1.234), ("007", "007"), ("2024-13-01", "2024-13-01"), ("1234567890123456789",) * 2,
     ("$5", "$5"), ("٣", "٣")],
)  # fmt: skip
def test_conversion(value, expected):
    result = convert_value(value)[0]
    assert result == expected and type(result) is type(expected)


def test_columna_mixta_queda_como_texto():
    assert convert_rows([["1"], ["x"]]) == ([["1"], ["x"]], ["text"])
    assert convert_rows([["1", "2"], ["3"]]) == ([[1, 2], [3]], ["number", "number"])


def test_normalizacion_de_texto():
    assert normalize_text("é​  a b\n\x00c") == "é a b c"
    assert normalize_text("ﬁ", "NFKC") == "fi" and normalize_text("ﬁ") == "ﬁ"
    assert "‍" in normalize_text("👨‍👩")
    assert normalize_text("a \r\n  b\n", keep_lines=True) == "a\n  b"


@given(st.text())
def test_normalizar_es_idempotente(value):
    once = normalize_text(value)
    assert normalize_text(once) == once


def test_urls_sin_seguimiento():
    assert strip_tracking("https://a.com/?utm_source=x&q=1&fbclid=2") == "https://a.com/?q=1"
    untouched = "https://a.com/?q=a%20b&ref=c"
    assert strip_tracking(untouched) == untouched


def test_fecha_y_encabezados():
    assert parse_datetime("2024-01-02T03:04:05Z").year == 2024
    assert parse_datetime("ayer") is None and parse_datetime(None) is None
    assert normalize_heading_levels([2, 4, 3, 2, 6]) == [1, 2, 2, 1, 2]


@given(st.lists(st.integers(1, 6)))
def test_encabezados_sin_saltos(levels):
    result = normalize_heading_levels(levels)
    assert all(b <= a + 1 for a, b in zip([0, *result], result, strict=False))


def test_bloques_repetidos():
    def block(i, value, kind="paragraph"):
        return Block(position=i, kind=kind, text=value)

    blocks = [block(0, LONG), block(1, "corto"), block(2, LONG.upper()), block(3, "corto"),
              block(4, LONG, "code")]  # fmt: skip
    kept, record = remove_repeated_blocks(blocks)
    assert [b.text for b in kept] == [LONG, "corto", "corto", LONG] and record.removed == 1
    assert [b.position for b in kept] == [0, 1, 2, 3]


def test_jaccard():
    a, b = shingles("uno dos tres cuatro cinco seis"), shingles("uno dos tres cuatro cinco siete")
    assert jaccard(a, a) == 1 and jaccard(a, b) == pytest.approx(1 / 3)
    empty = shingles("...")
    assert len(empty) == 0 and jaccard(empty, empty) == 1
    assert text_fingerprint("Hola  Mundo") == text_fingerprint("hola mundo")


SETS = st.frozensets(st.integers(0, 2**64 - 1)).map(lambda v: np.array(sorted(v), dtype=np.uint64))


@given(SETS, SETS)
def test_propiedades_jaccard(a, b):
    reference = len(set(a) & set(b)) / len(set(a) | set(b)) if len(a) or len(b) else 1
    assert jaccard(a, b) == jaccard(b, a) == reference
    assert jaccard(a, b) <= upper_bound(a, b)


def test_calidad():
    assert sum(WEIGHTS.values()) == pytest.approx(1)
    good = [Block(position=0, kind="heading", text="T"),
            Block(position=1, kind="paragraph", text=LONG * 3)]  # fmt: skip
    assert analyze(good, "T", "es", 200).score == 1
    assert analyze([], None, None, 404).score == 0


@given(st.text(alphabet="<>/=\"' abdtrhulpnev1&;", max_size=200))
def test_limpieza_tolera_cualquier_html(html):
    run(html)


def test_html_profundo():
    blocks, _, _ = run("<div>" * 1500 + "fin")
    assert text(blocks) == "fin"


def test_quita_enlaces_permanentes_de_encabezados():
    blocks, _, _ = run(f"<h2>Titulo <a class='id_link' href='#x'>#</a></h2><p>{LONG}</p>")
    assert blocks[0].text == "Titulo"
