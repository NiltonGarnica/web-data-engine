"""Evalua la deteccion de duplicados con copias alteradas de forma conocida.

python -m scripts.evaluar_duplicados --sizes 500 2000 5000
"""

import argparse
import itertools
import json
import random
import statistics
import sys
import time
from pathlib import Path

import numpy as np

from app.algorithms.jaccard import jaccard, shingles, upper_bound
from app.algorithms.minhash import MinHashLSH, estimate, signature
from app.algorithms.simhash import SimHashIndex, hamming, simhash
from app.benchmark.scheduling import disable_power_throttling

THRESHOLD = 0.85
WORDS = 400


def corpus(rng: random.Random, documents: int) -> list[str]:
    """Textos tipo Zipf; un tercio tiene una copia con palabras cambiadas o frases quitadas."""
    vocabulary = [f"palabra{i}" for i in range(20_000)]
    weights = list(itertools.accumulate(1 / (i + 10) for i in range(len(vocabulary))))
    texts: list[str] = []
    while len(texts) < documents:
        tokens = rng.choices(vocabulary, cum_weights=weights, k=WORDS)
        texts.append(" ".join(tokens))
        if rng.random() < 0.5 and len(texts) < documents:
            copy = list(tokens)
            if rng.random() < 0.5:
                for _ in range(rng.choice([1, 2, 4, 8, 16, 40])):
                    copy[rng.randrange(WORDS)] = rng.choice(vocabulary)
            else:
                start = rng.randrange(WORDS // 2)
                del copy[start : start + rng.choice([5, 20, 60, 150])]
            texts.append(" ".join(copy))
    rng.shuffle(texts)
    return texts


def scores(found: set, truth: set) -> dict:
    hits = len(found & truth)
    return {
        "precision": hits / len(found) if found else None,
        "recall": hits / len(truth) if truth else None,
        "found": len(found),
    }


def evaluate(documents: int, seed: int) -> dict:
    texts = corpus(random.Random(seed), documents)
    clock = time.perf_counter
    start = clock()
    sets = [shingles(t) for t in texts]
    shingle_s = clock() - start
    start = clock()
    truth = {
        (i, j)
        for j in range(documents)
        for i in range(j)
        if upper_bound(sets[i], sets[j]) >= THRESHOLD and jaccard(sets[i], sets[j]) >= THRESHOLD
    }
    brute_s = clock() - start

    # Implementacion anterior: conjuntos de Python. Es la referencia justa de velocidad.
    python_sets = [frozenset(s.tolist()) for s in sets]
    start = clock()
    found = set()
    for j in range(documents):
        for i in range(j):
            a, b = python_sets[i], python_sets[j]
            if min(len(a), len(b)) >= THRESHOLD * max(len(a), len(b)):
                common = len(a & b)
                if common >= THRESHOLD * (len(a) + len(b) - common):
                    found.add((i, j))
    sets_s = clock() - start
    assert found == truth

    start = clock()
    signatures = [signature(s) for s in sets]
    signature_s = clock() - start
    start = clock()
    lsh, pairs = MinHashLSH(), []
    for j, value in enumerate(signatures):
        pairs += [(i, j) for i in lsh.candidates(value)]
        lsh.add(j, value)
    lsh_s = clock() - start
    start = clock()
    verified = {(i, j) for i, j in pairs if jaccard(sets[i], sets[j]) >= THRESHOLD}
    verify_s = clock() - start
    estimated = {(i, j) for i, j in pairs if estimate(signatures[i], signatures[j]) >= THRESHOLD}
    errors = [
        abs(estimate(signatures[i], signatures[j]) - jaccard(sets[i], sets[j])) for i, j in pairs
    ]

    start = clock()
    fingerprints = [simhash(t) for t in texts]
    simhash_s = clock() - start
    start = clock()
    index, near = SimHashIndex(), set()
    for j, value in enumerate(fingerprints):
        near |= {(i, j) for i in index.near(value)}
        index.add(value)
    simhash_index_s = clock() - start
    wide = {}
    if documents <= 2000:
        values = np.array(fingerprints, dtype=np.uint64)
        for distance in (6, 10, 14):
            found = {
                (i, j)
                for j in range(documents)
                for i in np.flatnonzero(
                    np.bitwise_count(values[:j] ^ values[j]) <= distance
                ).tolist()
            }
            wide[f"simhash<={distance}"] = scores(found, truth)
    true_distances = [hamming(fingerprints[i], fingerprints[j]) for i, j in truth]
    return {
        "documents": documents,
        "pairs": documents * (documents - 1) // 2,
        "true_pairs": len(truth),
        "seconds": {
            "shingles": shingle_s,
            "jaccard_all_pairs_sets": sets_s,
            "jaccard_all_pairs_arrays": brute_s,
            "minhash_signatures": signature_s,
            "lsh_search": lsh_s,
            "lsh_verify": verify_s,
            "simhash": simhash_s,
            "simhash_index": simhash_index_s,
        },
        "shingle_bytes_per_document": {
            "array": statistics.fmean(s.nbytes for s in sets),
            "set": statistics.fmean(
                sys.getsizeof(s) + sum(map(sys.getsizeof, s)) for s in python_sets
            ),
        },
        "lsh_candidates": len(pairs),
        "quality": {
            "lsh+jaccard": scores(verified, truth),
            "lsh+estimate": scores(estimated, truth),
            "simhash<=3": scores(near, truth),
            **wide,
        },
        "minhash_mean_error": statistics.fmean(errors) if errors else None,
        "simhash_distance_of_true_pairs": {
            "median": statistics.median(true_distances),
            "max": max(true_distances),
        }
        if true_distances
        else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[500, 2000])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    disable_power_throttling()  # ver docs/fase-5.md
    results = [evaluate(n, args.seed) for n in args.sizes]
    text = json.dumps(results, indent=2)
    print(text)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
