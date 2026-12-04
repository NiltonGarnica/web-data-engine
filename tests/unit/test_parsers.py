from hypothesis import given
from hypothesis import strategies as st

from app.parsers.html_parser import parse_html
from app.scraping.scraper import decode_html

URL = "https://sitio.example/a/"


def test_articulo_completo(article):
    doc = parse_html(article, URL)
    assert doc.title == "Índices B-Tree"
    assert doc.language == "es"
    assert doc.canonical_url == "https://sitio.example/canonica"
    assert doc.metadata["description"] == ["Guía"]
    assert doc.metadata["og:title"] == ["OG"]
    assert [(h.level, h.text) for h in doc.headings] == [(1, "Los índices")]
    assert [(x.url, x.internal, x.rel) for x in doc.links] == [
        ("https://sitio.example/doc", True, []),
        ("https://otro.example/x", False, ["nofollow"]),
    ]
    assert doc.lists[0].ordered and doc.lists[0].items == ["uno"]
    assert doc.lists[1].items == ["dos"]
    assert doc.tables[0].caption == "T"
    assert doc.tables[0].headers == ["A", "B"]
    assert doc.tables[0].rows == [["1", "2"], ["1", "3"], ["4", "4"]]
    assert [(i.url, i.alt) for i in doc.images] == [("https://sitio.example/i.png", "Img")]
    assert doc.json_ld == [{"@type": "Article", "name": "x"}]
    assert doc.invalid_json_ld == 1
    assert "Un enlace interno." in doc.text.splitlines()
    assert "getElementById" not in doc.text and "svg" not in doc.text


def test_html_vacio():
    doc = parse_html("", URL)
    assert doc.title is None and doc.text == "" and doc.links == []


def test_html_malformado():
    doc = parse_html("<h1>a<p>b<table><tr><td>c<a href='http://[x'>d", URL)
    assert "c" in doc.text and doc.links == []


def test_span_enorme_se_limita():
    cell = "<td colspan=999999999 rowspan=-3>x"
    doc = parse_html(f"<table><tr>{cell}<tr><td colspan=5000>y</table>", URL)
    assert all(len(row) <= 100 for row in doc.tables[0].rows)


def test_anidamiento_profundo():
    assert "fin" in parse_html("<div>" * 3000 + "fin", URL).text


def test_tabla_anidada_no_mezcla_filas():
    doc = parse_html("<table><tr><td>a<table><tr><td>b</table></table>", URL)
    assert [len(t.rows) for t in doc.tables] == [1, 1]


@given(st.text(alphabet="<>/=\"' abtdrhul1&;", max_size=200))
def test_parser_tolera_cualquier_entrada(html):
    parse_html(html, URL)


def test_decodificacion():
    assert decode_html("ñ".encode("latin-1"), "text/html; charset=iso-8859-1") == "ñ"
    assert decode_html(b'<meta charset="latin-1">\xf1', "text/html").endswith("ñ")
    assert decode_html("ñ".encode(), "text/html; charset=inexistente") == "ñ"
    assert decode_html(b"\xef\xbb\xbfa", "") == "a"
