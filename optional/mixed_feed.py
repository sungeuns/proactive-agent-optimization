"""Local Google for WooCommerce catalog before, during and after a short sale."""

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

from tools import mixed_agent
from tools.sale_times import parse_time, require

from .woo import feed_export, launch

OUT = Path(__file__).resolve().parents[1] / "results/mixed-feed.json"
DIGEST = "ba3d0cda396f0efbf42c321bf6db34439fcc60140483ecf01e9cecb513e2700b"
DAY = 86400
PHASES = {"before": (0, 8), "during": (10, 16), "after": (18, 1799)}
ROLE = """if ($role==='launch' && in_array($input['op'],['mixSeed','mixRead'],true)) {
    require __DIR__.'/../mixed_feed.php';
    exit(1);
}
"""


def capture():
    with (
        patch.object(launch, "ROLE", ROLE + launch.ROLE),
        launch.shop() as ask,
    ):
        versions = ask("versions")
        plan = ask("launch", op="mixSeed")
        phases = {}
        for step, offset in [("before", 0), ("during", 10), ("after", 18)]:
            time.sleep(max(0, plan["anchor"] + offset - time.time()))
            phases[step] = ask("launch", op="mixRead", ids=plan["ids"])
            print(step, phases[step]["at"] - plan["anchor"], flush=True)
        return dict(versions=versions, phases=phases, **plan)


def summarize(trials):
    return json.loads(
        subprocess.check_output(
            ["node", Path(__file__).with_suffix(".cjs")],
            input=json.dumps(trials).encode(),
            timeout=15,
        )
    )


def build(trials):
    return {
        "mapper": feed_export.VERSION,
        "sha256": feed_export.SHA256,
        "trials": trials,
        "scores": summarize(trials),
    }


def check_phase(trial, phase, score):
    """Compare the JavaScript selection with independent Woo product state."""
    d = trial["phases"][phase]
    at, anchor = d["at"], trial["anchor"]
    lo, hi = PHASES[phase]
    require(anchor + lo <= at <= d["done"] <= anchor + hi)
    require((d["guest"], d["status"], d["orders"]) == (401, 200, 0))
    ids, live = trial["ids"], d["live"]
    require(len(ids) == len(d["products"]) == len(set(ids.values())) == 14)
    require(ids == {k: v["id"] for k, v in live.items()})
    require([r["offerId"] for r in d["products"]] == [f"gla_{i}" for i in ids.values()])
    saved = {row["id"]: row for row in d["admin"]}
    require(len(saved) == len(d["admin"]) == 13)
    require(set(saved) == {v["parent"] or v["id"] for v in live.values()})
    flash = live["flash"]
    require((flash["start"], flash["end"]) == (anchor + 9, anchor + 17))
    require(flash["active"] is (phase == "during"))
    require(flash["price"] == ("97500" if phase == "during" else "120000"))
    attrs = {row["offerId"]: row["productAttributes"] for row in d["products"]}
    entry = attrs[f"gla_{flash['id']}"]
    for key in ("salePriceEffectiveDate", "salePrice"):
        require((key in entry) == (phase != "after"))
    default = attrs[f"gla_{ids['open']}"]["salePriceEffectiveDate"]
    require(saved[ids["open"]]["date_on_sale_to_gmt"] is None)
    require(live["open"]["end"] is None)
    require(parse_time(default["startTime"]).timestamp() == live["open"]["start"])
    require(parse_time(default["endTime"]).timestamp() == live["open"]["start"] + DAY)
    expected = [
        [p["sku"], p["start"], p["end"]]
        for p in live.values()
        if not p["parent"]
        and p["sku"]
        and p["stock"] == "instock"
        and p["visibility"] == "visible"
        and p["start"]
        and p["end"]
        and at < p["start"] <= at + 30 * DAY
        and p["start"] < p["end"] <= at + 60 * DAY
    ]
    require(
        expected == score["windows"]
        and len(expected) == (3 if phase == "before" else 2)
    )
    require(score["all"] is None and score["direct"] == 0)
    require(len(score["timed"]) == len(expected) + 6)
    require([p[0] for p in expected] == score["visible"])
    text, settings = notice(at, expected)
    require(len(text) == score["releaseBytes"])
    plan = mixed_agent.review(text, settings)
    require(
        plan["times"] == score["oneRead"] and plan["covered"] == score["oneReadCovers"]
    )


def notice(at, windows):
    scope = {"store": "shop", "country": "KR", "currency": "KRW", "edition": "one"}
    return json.dumps(
        {"v": "when-1", "scope": scope, "created": at, "windows": windows},
        separators=(",", ":"),
    ), {
        "scope": scope,
        "created": at,
        "registeredAt": at,
        "items": [w[0] for w in windows],
        "approved": True,
        "until": at + 3 * DAY,
        "reserve": 1,
        "budget": 1,
        "slots": sorted({w[1] for w in windows}),
    }


def validate(data):
    require(
        data["mapper"] == feed_export.VERSION and data["sha256"] == feed_export.SHA256
    )
    trials, scores = data["trials"], data["scores"]
    require(len(trials) == len(scores) == len({s["anchor"] for s in trials}) == 2)
    for trial, report in zip(trials, scores, strict=True):
        versions = trial["versions"]
        require(
            versions["timezone"] == "Asia/Seoul"
            and versions["wordpress"] == "7.2"
            and versions["woocommerce"] == "11.4.1"
        )
        require(set(trial["phases"]) == set(report) == set(PHASES))
        for phase in PHASES:
            check_phase(trial, phase, report[phase])


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == DIGEST)
    data = json.loads(raw)
    validate(data)
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--measure",
        action="store_true",
        help="Run two new disposable stores without replacing the recorded trials",
    )
    if cli.parse_args().measure:
        result = build([capture(), capture()])
        validate(result)
    else:
        result = read()
        require(result["scores"] == summarize(result["trials"]))
    for i, score in enumerate(result["scores"], 1):
        print(f"Store {i}", {k: v["visible"] for k, v in score.items()})
