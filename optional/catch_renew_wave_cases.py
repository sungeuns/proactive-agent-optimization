"""Locked distinct watches, scopes and timings for a guest-only lab."""

from . import catch_renew_clock_cases as feed

SKUS = (*feed.SKUS, *(f"OW-{i:02d}" for i in range(8, 64)))
FACES = ("OW-A", "OW-C", "OW-F", "OW-G", "OW-16", "OW-32", "OW-48", "OW-63")
ZONE = "04524"
PRICES = {k: 96000 if i < 8 else 95000 + (31 * i) % 1001 for i, k in enumerate(SKUS)}
METHODS = ("cart", "one", "eight", "all", "blind", "repair")
ROUNDS = {s: METHODS[:4] if s == "plain" else METHODS for s in ("plain", "risk")}
EXCEPTIONS = {"OW-C", "OW-F"}


def groups(method, keys):
    if method == "cart":
        return [("cart", [k]) for k in keys]
    n = {"one": 1, "eight": 8}.get(method, 64)
    policy = "blind" if method in ("blind", "repair") else "full"
    visible = [k for k in keys if method != "repair" or k not in EXCEPTIONS]
    return [(policy, visible[i : i + n]) for i in range(0, len(visible), n)] + [
        ("cart", [k]) for k in keys if k not in visible
    ]


def settings(scene, duration):
    return dict(
        prices=PRICES,
        rates={ZONE: 4000, "63122": 4001},
        reserve="OW-C" if scene == "risk" else None,
        out=None,
        extra="OW-F" if scene == "risk" else "",
        ends=dict.fromkeys(SKUS, duration),
    )


def matrix(rep):
    return [
        (scene, fmt, m)
        for scene, methods in ROUNDS.items()
        for fmt in ("html", "json")
        for m in methods
    ][:: -1 if rep else 1]
