"""Masks apply only to historical evidence. Final offers always have a fresh quote."""

from . import catch_renew_wave_cases as plan

METHODS = ("now", "skip", "block", "infer", "once", "adaptive", "missing", "all")
SCENES = ("partial", "outage")
SAFE = METHODS[3:]


def matrix(rep):
    return [
        (scene, fmt, m) for scene in SCENES for fmt in ("html", "json") for m in METHODS
    ][:: -1 if rep else 1]


def mask(scene, records):
    visible = {}
    archive = {}
    for i, k in enumerate(plan.SKUS):
        observed = []
        for r, rows in enumerate(records, 1):
            u, s, f, q, h = rows[k]
            total = u + s + f
            stock = int(q > h)
            absent = scene == "outage" and (
                (r == 2 and i % 4 == 0) or (r == 3 and i % 4 == 1)
            )
            if 2 <= r <= 5:
                archive[k, r] = None if absent else (total, stock)
            if scene == "partial":
                if (
                    (r == 2 and i % 8 == 0)
                    or (r == 3 and i % 8 == 1)
                    or (r == 5 and k == "OW-F")
                ):
                    total = None
                if (r == 2 and i % 4 == 3) or (r == 3 and i % 8 == 2):
                    stock = None
            else:
                if r == 2:
                    total = None
                if r == 3:
                    stock = None
            observed.append((total, stock))
        visible[k] = observed
    return visible, archive
