"""Public aggregate revalidation under staggered agent demand."""

from . import catch_renew_wave_cases as wave

BASE = ("one", "drain", "wait", "board")
EXTRA = ("full", "patch", "early")
CHANGES = ("OW-C", "OW-F")
SCENES = ("spread", "add", "remove")


def schedule(scene, rep):
    first = [k for k in wave.SKUS if k not in CHANGES and k not in ("OW-48", "OW-63")][
        :32
    ]
    second = [k for k in wave.SKUS if k not in first]
    stride = -1 if rep else 1
    if scene == "spread":
        return {k: i * 900 // 63 for i, k in enumerate(wave.SKUS[::stride])}
    return {k: 0 for k in first[::stride]} | {k: 910 for k in second[::stride]}


def matrix(rep):
    return [
        (s, f, m)
        for s in SCENES
        for f in ("html", "json")
        for m in (BASE if s == "spread" else BASE + EXTRA)
    ][:: -1 if rep else 1]
