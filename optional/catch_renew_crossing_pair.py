"""Offline audit of the post hoc ABBA / BAAB document format trial."""

import json
from collections import Counter

from . import catch_renew_crossing as core
from .catch_renew_crossing import ROOT, app, need, ref, sha

METHODS = ("history-html", "history-json")
PATH = ROOT / "results/measured/catch-renew-crossing-pair.json"
PLAN = ROOT / "research/catch-renew-crossing-pair-plan.ko.md"
LIVE = ROOT / "optional/catch_renew_crossing_pair_live.py"
PINS = {
    PLAN: "adfaadb20225f7602d0853f8594d1c47a963d1a6d5d80b13c1900dd7072be105",
    LIVE: "46a68563438d6d70e7daf8c1e76d75b2ab6f55f9d03803290fd8e59d09eeefd0",
}
CAPTURE = "11c62f506905851f0b8daec8e4b1450c90a1a3c0e3df9d75d4b06d4e7cb68f61"


def read():
    for path, pin in PINS.items():
        need(sha(path.read_bytes()) == pin)
    raw = PATH.read_bytes()
    need(sha(raw) == CAPTURE)
    return json.loads(raw)


def check_harness(doc):
    from .catch_renew_roster_kit import guarded

    paths = [
        "optional/catch_renew_crossing_browser.cjs",
        "tools/offerwatch_renew_crossing.js",
        "optional/catch_renew_finishline_live.py",
        "optional/catch_renew_shelfstart_woo.php",
        "optional/catch_renew_shelfstart_woo_live.py",
        "tools/offerwatch_renew_finishline.js",
        "optional/catch_renew_crossing_live.py",
        "optional/woo/bootstrap.php",
    ]
    expected = {(ROOT / p).name: sha((ROOT / p).read_bytes()) for p in paths}
    expected[app.APP] = sha(guarded())
    ref.same(doc["hashes"], expected, "capture harness")


def block(w, name, z, rep, previous, results):
    g = w["groups"][z]
    need(g["fail"] is False)
    at = g["public"]["at"]
    need(previous <= at <= g["start"] < g["end"])
    oracle = w["frames"][2]
    ref.same(g["public"], oracle["public"] | {"at": at}, "public revision")
    need(tuple(g["bills"]) == ref.SKU)
    for key, bill in g["bills"].items():
        need(g["start"] <= bill["started"] <= bill["finished"] <= g["end"])
        core.answer(oracle["carts"][z], key, bill)

    previous = g["end"]
    odd = (rep + ref.WORLD.index(name) + ref.ZONE.index(z)) % 2
    a, b = METHODS[::-1] if odd else METHODS
    for row, method in zip(g["records"], (a, b, b, a), strict=True):
        previous, score = core.verify_one(row, method, w["frames"], g, z, previous)
        results[method].append(
            score
            | {
                "rep": rep,
                "name": name,
                "zone": z,
                "fail": False,
                "prepare": g["end"] - g["start"],
            }
        )
    return previous


def validate(doc):
    check_harness(doc)
    need(doc["browser"] == "153.0.8010.12" and len(doc["runs"]) == 2)
    results = {method: [] for method in METHODS}
    previous = 0
    for rep, run in enumerate(doc["runs"]):
        ref.same(run["versions"], ref.VERSIONS, "versions")
        ref.same(run["ids"], ref.IDS, "SKU ids")
        ref.same(run["end"], [0, 0, 0], "cleanup")
        step = -1 if rep else 1
        need(tuple(run["worlds"]) == ref.WORLD[::step])
        for name, w in run["worlds"].items():
            previous = app.reference(w["frames"], name, previous)
            need(tuple(w["groups"]) == ref.ZONE[::step])
            for z in w["groups"]:
                previous = block(w, name, z, rep, previous, results)
    for rows in results.values():
        need(len(rows) == 24 and sum(x["eligible"] for x in rows) == 88)
    return results


def verified():
    return validate(read())


def outcomes(data):
    """One vote per four-screen block. Positive margins favor JSON."""
    sums = {}
    for method in METHODS:
        sizes = Counter()
        sums[method] = Counter()
        for r in data[method]:
            key = (r["rep"], r["name"], r["zone"])
            sizes[key] += 1
            sums[method][key] += r["correct"]
        need(sizes and set(sizes.values()) == {2})
    html, structured = (sums[m] for m in METHODS)
    need(html.keys() == structured.keys())
    margins = [structured[key] - html[key] for key in html]
    return {
        "win": sum(x > 0 for x in margins),
        "tie": margins.count(0),
        "loss": sum(x < 0 for x in margins),
    }


def summary(data):
    def report(rows):
        return {"stats": core.stats(rows), "json_blocks": outcomes(rows)}

    by_installation = [
        report({m: [r for r in data[m] if r["rep"] == rep] for m in METHODS})
        for rep in (0, 1)
    ]
    return report(data) | {"installations": by_installation}


if __name__ == "__main__":
    print(json.dumps(summary(verified()), indent=2))
