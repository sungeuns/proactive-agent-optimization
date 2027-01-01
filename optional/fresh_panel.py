"""Frozen turns for catch-up after one public variant message."""

from pathlib import Path

from tools import option_updates as u
from tools import variants as v

from .variant_panel import CLOSED, utc

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/fresh-woo.json"
PROGRESS = ROOT / "artifacts/fresh-seven-progress.json"
KEYS = ("cached", "all", "html", "linked", "last", "one", "three", "fetch")
SIZES = tuple(range(1, 25))
PLAN = tuple(
    (mode, steps, 1 + (7 * (6 * i + j) + 5) % 24)
    for i, steps in enumerate((1, 2, 3, 5))
    for j, mode in enumerate(("drop", "stock", "rule", "rise", "deep", "double"))
) + tuple(
    (mode, steps, 1 + (5 * j + steps) % 24)
    for steps in (1, 3)
    for j, mode in enumerate(("revoked", "over", "late", "cold"))
)
OPEN = CLOSED | {"before_coupon": True}
SECONDS = 5


def sku(i):
    return f"SIZE-{i}"


def approval(i, expires):
    return {
        "synthetic_approved": True,
        "group": "SIZE",
        "allowed": [sku(i)],
        "sizes": {sku(i): str(i)},
        "ceiling": 100000,
        "coupon": 10000,
        "preference": "total",
        "expires": utc(expires),
    }


def data(case):
    mode, steps, target = case
    state = {i: [150000, True] for i in SIZES}
    if mode in ("rule", "stock"):
        state[target] = [100000, mode != "stock"]
    if mode == "rise":
        state[target] = [96000, True]
    before = mode != "rule"
    history = []

    def sample():
        history.append(
            {
                "items": [
                    {"sku": sku(i), "size": str(i), "price": p, "stock": stock}
                    for i, (p, stock) in state.items()
                ],
                "terms": dict(OPEN if before else CLOSED),
            }
        )

    sample()
    before = True
    if mode != "late":
        state[target] = [{"deep": 105000, "over": 99000}.get(mode, 100000), True]
    if mode in ("double", "late"):
        state[target % 24 + 1] = [96000, True]
    sample()
    for n in range(1, steps):
        other = (target + n) % 24 + 1
        state[other] = [130000 + n * 100, True]
        sample()
    if mode == "late":
        state[target] = [100000, True]
        sample()
    return history


def publications(records, deadline):
    return [
        record | {"group": "SIZE", "revision": idx, "until": utc(deadline)}
        for idx, record in enumerate(records, 1)
    ]


def mail(key, history):
    doc = history[-1]
    if key in ("html", "linked"):
        return v.render(doc, key == "linked")
    if key in ("one", "three"):
        return u.encode(u.build(history[-(2 if key == "one" else 4) :]))
    note = f"<p>SIZE {doc['revision']} {doc['until']}</p>"
    if key == "last":
        event = u.build(history[-2:])
        changed = (
            "ALL"
            if history[-2]["terms"] != doc["terms"]
            else ",".join(row["sku"] for row in event["edits"])
        )
        note += f"\n<p>Check {changed}</p>"
    return note


def process(key, body, base, active, fetch):
    if not active:
        return "revoked", None, []
    first = next(iter(active.values()))
    if key in ("html", "linked"):
        doc = v.parse(body)
        state = "full"
    elif key in ("one", "three"):
        state, doc = u.resolve(base, u.decode(body), fetch)
        if state not in ("merged", "recovered"):
            return state, None, []
    else:
        lines = body.split("\n")
        group, rev, until = lines[0][3:-4].split(" ")
        v.require(
            group == first["group"] and lines[0] == f"<p>SIZE {int(rev)} {until}</p>"
        )
        v.stamp(until)
        if key == "fetch":
            state = "fetched"
            doc = fetch()
            v.require(doc["revision"] >= int(rev))
        else:
            if key == "cached":
                if base is None:
                    return "empty", None, []
                state = "cached"
                doc = base
            else:
                targets = list(active)
                if key == "last" and lines[1] != "<p>Check ALL</p>":
                    keys = (
                        lines[1]
                        .removeprefix("<p>Check ")
                        .removesuffix("</p>")
                        .split(",")
                    )
                    targets = [s for s in targets if s in keys]
                return (
                    "direct",
                    {"revision": int(rev), "until": until, "group": group},
                    targets,
                )
    return (
        state,
        doc,
        [name for name, local in active.items() if v.candidates(local, doc)],
    )
