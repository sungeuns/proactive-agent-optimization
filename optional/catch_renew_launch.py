"""Recompute screen exposure, controls, timing and shared-path counts offline."""

import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_launch_kit as kit
from . import catch_renew_launch_source as src
from .catch_renew_watchlist import continuous, need, pixels

OUT = kit.ROOT / "results/catch-renew-launch.json"
PINS = {
    "main": "eb51d957b54e6c58d9dd200be27339ceb47cbea3467cdef37465f924b14e1019",
    "mirror": "b1f3b54429352452ed3730b9feef11601b42396e95e85b547037ba9987ce1cab",
}
LANES = ("manual", "link", "json30", "html30", "fixed30")
CASES = (
    "scheduled",
    "fee",
    "cancel",
    "lower",
    "sold",
    "hidden",
    "withdraw",
    "surprise",
    "reveal",
)
VALID = ("scheduled", "lower", "surprise", "reveal")
BASE = "/wp-json/offerwatch/v1/"
URL = "https://shop.invalid" + BASE + "catalog#offerwatch=10.CL-01"


def raw(which):
    blob = (OUT.parent / "measured" / f"catch-renew-launch-{which}.json").read_bytes()
    need(sha256(blob).hexdigest() == PINS[which])
    return json.loads(blob)


def score(row, lane, i):
    log = row["logs"][lane]
    reads = log["reads"]
    events = log["events"]
    case = row["case"]
    t = row["start"] * 1000
    end = row["end"] * 1000
    need(reads[0][2] == "catalog" and all(v[2] == "bulletin" for v in reads[1:]))
    need(
        all(
            a <= b and a // 1000 <= at <= b // 1000 and b - a <= 3000
            for a, b, _, at, _, _ in reads
        )
    )
    need(all(a[1] <= b[0] for a, b in pairwise(reads)))
    need(reads[0][5] == 1 and reads[1][5] == int(lane == "html30"))
    need(events[0][1] == {"status": "added", "count": 1, "as_of": reads[0][3]})
    need(reads[0][1] <= events[0][0] <= reads[1][0])
    need(
        events[1][1]["status"] == "waiting"
        and reads[1][1] <= events[1][0] <= row["change"][0]
    )
    need(
        reads[1][4]
        == (
            None
            if case in ("reveal", "surprise") or lane == "fixed30"
            else row["start"]
        )
    )
    if case == "withdraw":
        need(log.get("withdraw") == 1)
    if case == "reveal" and lane in ("json30", "html30"):
        need(len(reads) == 4 and reads[2][4] == row["start"])
        need(row["change"][1] < reads[2][0] < t)
    need(all(a[1]["status"] in ("added", "waiting", "submitted") for a in events))
    need(len(events) == len(reads))
    for before, after in pairwise(events[1:]):
        need(
            before[1]["status"] == "waiting"
            and before[1]["next"] * 1000 <= after[0] + 1
        )
    if events[-1][1]["status"] == "waiting" and case != "withdraw":
        need(events[-1][1]["next"] * 1000 >= end)
    label = "lower" if case == "lower" else "exact"
    interval, late = continuous(row["frames"], i, label, t, end)
    seen = bool(interval and interval[1] - interval[0] >= 300)
    actual = [a for a in events if a[1]["status"] == "submitted"]
    need(len(actual) <= 1 and not late)
    if actual:
        event = actual[0][1]
        need(case in VALID and event["sku"] == "CL-01" and event["id"] == 10)
        need(event["total_krw"] == (99000 if case == "lower" else 100000))
        need(event["until"] == row["end"] and event["as_of"] == reads[-1][3])
        need(t <= reads[-1][0] <= reads[-1][1] <= actual[0][0] < end)
    else:
        need(not interval)
    need(not seen or len(actual) == 1)
    return {
        "visible": [x - t for x in interval] if seen else [],
        "submitted": len(actual),
        "reads": len(reads),
        "unknown": sum(f[i] == "unknown" for f in row["frames"]),
    }


def derive(data, upgrade):
    need(data["zip_sha256"] == sha256(kit.seller()).hexdigest())
    need(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    need(
        data["ui"]
        == [
            {"before": None, "upgrade": upgrade},
            {"link": URL, "other": None},
            {"after": None},
        ]
    )
    need(
        data["checks"][0] == {"status": "ready", "listed": 1, "active": 0, "next": None}
    )
    need(data["checks"][1]["total_krw"] == 125000 and data["checks"][1]["in_stock"])
    pixels(data)
    need([r["case"] for r in data["rows"]] == list(CASES))
    need(
        all(
            m == "GET"
            and path in (BASE + "catalog", BASE + "bulletin")
            and size == 0
            and keys
            == ["accept", "accept-encoding", "cache-control", "connection", "host"]
            for m, path, size, keys in data["audit"]
        )
    )
    counts = Counter({"catalog": 5, "bulletin": 1})
    lanes = {}
    for r in data["rows"]:
        start = r["start"] * 1000
        need(r["end"] == r["start"] + 3 and r["change"][0] <= r["change"][1] < start)
        need(r["frames"][0][0] < start and r["frames"][-1][0] >= start + 3000)
        need(all(len(a) == 6 and a[0] <= b[0] for a, b in pairwise(r["frames"])))
        need(list(r["logs"]) == list(LANES))
        lanes[r["case"]] = {}
        for i, k in enumerate(LANES, 1):
            res = score(r, k, i)
            lanes[r["case"]][k] = res
            counts["catalog"] += res["reads"] if k == "html30" else 1
            counts["bulletin"] += 0 if k == "html30" else res["reads"] - 1
    need(counts == Counter(req[1].split("/")[-1] for req in data["audit"]))
    return lanes


def digest():
    samples = {}
    counts = {}
    for name in PINS:
        data = raw(name)
        counts[name] = len(data["audit"])
        samples[name] = derive(data, name == "mirror")
    results = {
        k: sum(bool(m[c][k]["visible"]) for m in samples.values() for c in VALID)
        for k in LANES
    }
    controls = sum(
        1
        for m in samples.values()
        for c in m
        if c not in VALID
        for r in m[c].values()
        if not r["submitted"] and not r["visible"]
    )
    need(controls == 50)
    sources = [
        *kit.MODULES,
        src.SETUP,
        "tools/offerwatch_renew_bulletin_woo.php",
        "optional/catch_renew_bulletin_wide_source.py",
        "optional/catch_renew_bulletin_tls.py",
        "optional/catch_renew_watchlist_live.py",
        "optional/catch_renew_watchlist_native.php",
        "optional/native_display.py",
        "optional/woo/bootstrap.php",
        "optional/woo/runtime.py",
        "research/catch-renew-launch-plan.ko.md",
    ]
    sources += [
        "optional/catch_renew_launch_" + s
        for s in ("web.py", "browser.cjs", "run.sh", "source.py", "live.py")
    ]
    return {
        **samples,
        "correct": results,
        "valid": 8,
        "controls": controls,
        "wrong": 50 - controls,
        "requests": counts,
        "sha256": {k: sha256(kit.source(k)).hexdigest() for k in sorted(sources)},
    }


def check():
    result = digest()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(check()["correct"])
