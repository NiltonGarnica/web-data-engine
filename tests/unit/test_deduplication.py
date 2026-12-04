import random
import subprocess
import sys
from uuid import uuid4

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from selectolax.lexbor import LexborHTMLParser

from app.algorithms.chunking import chunk, count_words
from app.algorithms.content_density import descend, measure
from app.algorithms.jaccard import jaccard, shingles, upper_bound
from app.algorithms.minhash import (
    PERMUTATIONS,
    MinHashLSH,
    candidate_probability,
    estimate,
    signature,
)
from app.algorithms.simhash import SimHashIndex, hamming, simhash
from app.preprocessing.deduplicator import DuplicateIndex, Match
from app.schemas.silver import Block

RNG = random.Random(1)
VOCABULARY = [f"termino{i}" for i in range(2000)]


def text_of(n, rng=RNG):
    return " ".join(rng.choice(VOCABULARY) for _ in range(n))


def change(text, ratio, rng=RNG):
    return " ".join(w if rng.random() > ratio else rng.choice(VOCABULARY) for w in text.split())


def test_minhash_estima_jaccard():
    for common in (0, 250, 500, 900, 1000):
        values = np.unique(np.random.default_rng(common).integers(0, 2**64, 2000, np.uint64))
        a, b = values[:1000], values[1000 - common : 2000 - common]
        error = abs(estimate(signature(a), signature(b)) - jaccard(a, b))
        assert error < 4 * 0.5 / PERMUTATIONS**0.5


def test_minhash_no_depende_del_orden_ni_de_lotes():
    values = np.arange(10_000, dtype=np.uint64)
    assert np.array_equal(signature(values), signature(values[::-1]))
    parts = np.minimum(signature(values[:7000]), signature(values[7000:]))
    assert np.array_equal(signature(values), parts)


def test_firmas_iguales_entre_procesos():
    code = (
        "from app.algorithms.simhash import simhash;"
        "from app.algorithms.minhash import signature;"
        "from app.algorithms.jaccard import shingles;"
        "t='uno dos tres cuatro cinco seis siete';"
        "print(simhash(t), signature(shingles(t)).sum())"
    )
    runs = {subprocess.check_output([sys.executable, "-c", code]) for _ in range(2)}
    assert len(runs) == 1


def test_probabilidad_lsh():
    assert candidate_probability(0) == 0 and candidate_probability(1) == 1
    assert candidate_probability(0.85) > 0.99999 and candidate_probability(0.7) > 0.999
    assert candidate_probability(0.1) < 0.01


def test_lsh_encuentra_iguales_y_descarta_distintos():
    lsh = MinHashLSH()
    signatures = [signature(shingles(text_of(300))) for _ in range(50)]
    for i, value in enumerate(signatures):
        lsh.add(i, value)
    assert all(lsh.candidates(v) == [i] for i, v in enumerate(signatures))


def test_simhash():
    original = text_of(500)
    assert simhash(original) == simhash(original.upper().replace(" ", "\n"))
    similar = hamming(simhash(original), simhash(change(original, 0.01)))
    different = hamming(simhash(original), simhash(text_of(500)))
    assert similar < 12 < different
    assert simhash("") == simhash("...") == 0 and simhash("a") != 0
    assert hamming(0, 2**64 - 1) == 64


@settings(max_examples=50)
@given(
    st.lists(st.integers(0, 2**64 - 1), min_size=1, max_size=30),
    st.sets(st.integers(0, 63), max_size=3),
)
def test_indice_simhash_no_omite_distancia_tres(values, flips):
    index = SimHashIndex()
    for value in values:
        index.add(value)
    query = values[0]
    for bit in flips:
        query ^= 1 << bit
    expected = [i for i, v in enumerate(values) if hamming(v, query) <= 3]
    assert index.near(query) == expected and 0 in expected
    with pytest.raises(ValueError):
        index.near(query, 4)


class BruteIndex:
    """Referencia: compara contra todo."""

    def __init__(self):
        self.items = []

    def find(self, bronze_id, text, threshold):
        own, best = shingles(text), None
        for _, text_shingles, original, root in self.items:
            if " ".join(original.casefold().split()) == " ".join(text.casefold().split()):
                return Match("exact_duplicate", root, 1.0)
            if upper_bound(own, text_shingles) >= threshold:
                score = jaccard(own, text_shingles)
                if score >= threshold and (best is None or score > best[0]):
                    best = (score, root)
        return Match("near_duplicate", best[1], round(best[0], 4)) if best else Match("unique")

    def add(self, id, text, root):
        self.items.append((id, shingles(text), text, root or id))


@pytest.mark.parametrize("threshold", [0.3, 0.7, 0.85, 0.95])
def test_indice_equivale_a_fuerza_bruta(threshold):
    rng = random.Random(7)
    texts = []
    for _ in range(40):
        base = text_of(200, rng)
        texts += [base, base, *(change(base, r, rng) for r in (0.005, 0.01, 0.03, 0.1))]
    rng.shuffle(texts)
    fast, brute = DuplicateIndex(), BruteIndex()
    statuses = set()
    for text in texts:
        id, bronze = uuid4(), uuid4()
        match = fast.find(bronze, text, threshold)
        assert match == brute.find(bronze, text, threshold)
        statuses.add(match.status)
        fast.add(id, bronze, text, match.duplicate_of)
        brute.add(id, text, match.duplicate_of)
    assert statuses == {"unique", "exact_duplicate", "near_duplicate"}


def test_indice_ignora_textos_sin_palabras():
    index = DuplicateIndex()
    index.add(uuid4(), uuid4(), "...", None)
    assert index.find(uuid4(), "...", 0.85).status == "not_compared"


def test_densidad():
    tree = LexborHTMLParser(
        "<body><div id=n><a>uno dos</a></div><div id=c><h1>T</h1><p>"
        + "texto propio " * 20 + "</p></div></body>"
    )  # fmt: skip
    assert measure(tree.css_first("#n")).score == 0
    assert measure(tree.css_first("#c")).score == 1
    assert descend(tree.body).id == "c"
    empty = LexborHTMLParser("<body><div></div></body>")
    assert measure(empty.body).score == 0 and descend(empty.body).tag == "body"


def block(i, text, kind="paragraph", path=()):
    return Block(position=i, kind=kind, text=text, heading_path=list(path))


DOC = [
    block(0, "Titulo", "heading"),
    block(1, "uno dos tres", path=["Titulo"]),
    block(2, "cuatro cinco seis siete", path=["Titulo"]),
    block(3, "Otra", "heading", ["Titulo"]),
    block(4, "ocho nueve diez", path=["Titulo", "Otra"]),
]


def test_estrategias_de_fragmentos():
    fixed = chunk(DOC, "fixed", 8)
    assert [c.positions for c in fixed] == [(0, 1, 2), (3, 4)]
    assert [c.size for c in fixed] == [8, 4]
    assert [c.positions for c in chunk(DOC, "paragraph", 8)] == [(0,), (1,), (2,), (3,), (4,)]
    heading = chunk(DOC, "heading", 100)
    assert [c.positions for c in heading] == [(0, 1, 2), (3, 4)]
    assert heading[1].heading_path == ("Titulo", "Otra")
    assert chunk([], "fixed", 5) == []


def test_solapamiento():
    parts = chunk([block(i, f"a{i} b{i}") for i in range(5)], "fixed", 4, overlap=2)
    assert [c.positions for c in parts] == [(0, 1), (1, 2), (2, 3), (3, 4)]


def test_parametros_invalidos_de_fragmentos():
    for arguments in ({"limit": 0}, {"limit": 5, "overlap": 5}, {"limit": 5, "overlap": -1}):
        with pytest.raises(ValueError):
            chunk(DOC, "fixed", **arguments)
    with pytest.raises(ValueError):
        chunk(DOC, "heading", 5, overlap=1)


@settings(max_examples=150, deadline=None)
@given(
    st.lists(
        st.text(alphabet="ab ñ\n", min_size=1, max_size=60).filter(lambda t: t.strip()), max_size=8
    ),
    st.sampled_from(["fixed", "paragraph", "heading"]),
    st.integers(1, 12),
    st.sampled_from([count_words, len]),
)
def test_fragmentos_respetan_el_limite_y_no_pierden_texto(texts, strategy, limit, count):
    chunks = chunk([block(i, t) for i, t in enumerate(texts)], strategy, limit, count)
    assert all(0 < c.size <= limit and c.size == count(c.text) for c in chunks)
    joined = "".join("".join(c.text.split()) for c in chunks)
    assert joined == "".join("".join(t.split()) for t in texts)
    positions = [p for c in chunks for p in c.positions]
    assert positions == sorted(positions)


def test_palabra_mas_larga_que_el_limite():
    assert [c.text for c in chunk([block(0, "abcdefgh")], "fixed", 3, len)] == ["abc", "def", "gh"]


def test_solapamiento_nunca_supera_el_limite():
    sizes = [2, 2, 5, 1, 4, 3, 6, 1]
    blocks = [block(i, " ".join(["x"] * n)) for i, n in enumerate(sizes)]
    for limit in range(2, 9):
        for overlap in range(limit):
            parts = chunk(blocks, "fixed", limit, overlap=overlap)
            assert all(c.size <= limit for c in parts)
            assert {p for c in parts for p in c.positions} == set(range(len(sizes)))
