"""Validate the observed screen, HTTP exchange and local consent timeline independently."""

import base64
import json
import zlib
from hashlib import sha256
from itertools import pairwise
from statistics import median

from . import catch_renew_watchlist_kit as kit

OUT = kit.ROOT / "results/catch-renew-watchlist.json"
RAW = OUT.parent / "measured" / OUT.name
PINS = [
    "6d33b07a40e6a8aa542ed33c8b52c9aaae37029fa7626cfe29fb46d7b0e78746",
    "6c166aab42c589114d5c67886a8f7e5bce287e5997f7f28644a07211a8b32b07",
    "1584d743d6ee8b4baadb1e4fdd8d04eaf51f91624b52c232a061c09eba235096",
]
LANES = ("fixed", "preview", "fast")
EDGES = ("cancel", "fee", "stock", "lower", "hide", "remove")


def need(ok):
    if not ok:
        raise ValueError("Watchlist screen evidence mismatch")


def original(which):
    path = RAW.with_name(RAW.stem + ["", "-controls", "-transport"][which] + ".json")
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == PINS[which])
    return json.loads(raw)


def pixels(data):
    need(set(data["templates"]) == {"blank", "exact", "wrong", "lower"})
    for k, v in data["templates"].items():
        b = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(b) == 620 * 170 * 4 and data["pixels"][sha256(b).hexdigest()] == k)


def fingerprints():
    names = [
        kit.PHP,
        *kit.MODULES,
        "research/catch-renew-watchlist-plan.ko.md",
        "optional/native_display.py",
        "optional/catch_renew_cartlink_native_live.py",
        "optional/catch_renew_watchlist_live.py",
        "optional/catch_renew_watchlist_run.sh",
        "optional/catch_renew_watchlist_native_live.py",
        "optional/catch_renew_watchlist_native.php",
    ]
    return {name: sha256(kit.source(name)).hexdigest() for name in names}


def continuous(frames, index, label, start, end):
    # Do not interpolate across missing frames or count queue acceptance as display.
    streak = []
    best = []
    late = 0
    for f in frames:
        t = f[0]
        state = f[index]
        need(state in (label, "blank", "unknown"))
        if state == label:
            need(t >= start)
            late += int(t >= end)
        if state != label or t >= end:
            streak = []
            continue
        if streak and t - streak[-1] > 100:
            streak = []
        streak.append(t)
        if not best or streak[-1] - streak[0] > best[1] - best[0]:
            best = [streak[0], streak[-1]]
    return best, late


def audit(record, lane, idx):
    phase, case = record["phase"], record["case"]
    start, end = record["start"], record["end"]
    t = start * 1000
    need(end == start + 2)
    first = t - phase * 1000
    add = record["add"][lane]
    need(len(add["http"]) == 1 and len(add["events"]) == 1)
    registered, ok = add["events"][0]
    need(ok["status"] == "added" and ok["sku"] == "CL-01" and ok["base"] == 125000)
    need(registered < first and ok["until"] > end)
    baseline = add["http"][0][-1][0]
    need(baseline[1:] == ["CL-01", 120000, 120000, 5000, True, None, None, None])
    probe = record["probe"]
    need(t <= probe[0] <= probe[1] < end * 1000)
    expected = {"cancel": 120000, "hide": None, "lower": 94000}.get(case, 95000)
    need(probe[2:] == [404 if case == "hide" else 200, expected])
    need(record["tick"][0] >= t + 1000)
    result = record["agents"][lane]
    http, events = result["http"], result["events"]
    need(len(http) == len(events))
    need(
        len(http)
        == (1 if case == "remove" else (phase + 1) // 2 + 1 if lane == "fast" else 2)
    )
    need(first <= http[0][0] < first + 400 and http[0][1] < t)
    announced = baseline[:6] + [95000, start, end]
    need(http[0][-1] == [announced if lane == "preview" else baseline])
    for i, ((sent, received, at, items), (reported, event)) in enumerate(
        zip(http, events)
    ):
        need(sent <= received <= reported and sent // 1000 <= at <= received // 1000)
        if i:
            need(abs(events[i - 1][1]["next"] * 1000 - sent) < 300)
        if i < len(http) - 1:
            need(event["status"] == "waiting")
        if at < start and lane != "preview":
            need(items == [baseline])
    if case == "remove":
        need(record["change"]["events"][0][1] == {"removed": 1})
    else:
        _, received, at, items = http[-1]
        if case == "hide":
            need(items == [])
        else:
            need(len(items) == 1)
            item = items[0]
            need(
                item[:3] == baseline[:3]
                and item[4] == (5001 if case == "fee" else 5000)
            )
            need(item[5] == (case != "stock"))
            if start <= at < end:
                need(item[3] == expected)
                need(
                    item[6:]
                    == ([None] * 3 if case == "cancel" else [expected, start, end])
                )
    _, output = events[-1]
    submitted = output["status"] == "submitted"
    if submitted:
        need(case in ("phase", "lower") and start <= http[-1][2] < end)
        need(output["total_krw"] == expected + 5000 and output["until"] == end)
        need(output["sku"] == "CL-01" and output["id"] == baseline[0])
    else:
        need(output["status"] in {"waiting", "unconfirmed", "late"})
    frames = record["frames"]
    need(frames[0][0] < t and frames[-1][0] > end * 1000)
    need(all(0 < q[0] - p[0] < 200 for p, q in pairwise(frames)))
    label = "lower" if case == "lower" else "exact"
    seen, late = continuous(frames, idx, label, t, end * 1000)
    if seen:
        need(submitted and seen[0] >= max(probe[1], http[-1][1]))
    span = [v - t for v in seen]
    return {
        "reads": len(http),
        "submitted": submitted,
        "responseMs": http[-1][1] - t if len(http) > 1 else None,
        "visible": span,
        "success": bool(span and span[1] - span[0] >= 300),
        "label": label if seen else "blank",
        "afterEndSamples": late,
        "unknown": sum(f[idx] == "unknown" for f in frames),
    }


def derive():
    main, edge, transport = [original(i) for i in range(3)]
    for data in (main, edge, transport):
        pixels(data)
        need(data["pixels"] == main["pixels"])
    need([r["phase"] for r in main["records"]] == list(range(1, 24, 2)))
    need([r["case"] for r in edge["records"]] == list(EDGES))
    rows = {}
    for rec in main["records"]:
        need(rec["case"] == "phase")
        rows[str(rec["phase"])] = {k: audit(rec, k, i) for i, k in enumerate(LANES, 1)}
    controls = {r["case"]: audit(r, "preview", 1) for r in edge["records"]}
    early = transport["records"][0]
    need(early["agents"]["preview"]["events"][-1][1]["status"] == "unconfirmed")
    need(all(f[2] == "blank" for f in early["frames"]))
    counts = {}
    for key in LANES:
        r = [v[key] for v in rows.values()]
        hits = [x["visible"][0] for x in r if x["success"]]
        counts[key] = {
            "reads": sum(x["reads"] for x in r),
            "submitted": sum(x["submitted"] for x in r),
            "displayed": len(hits),
            "medianMs": median(hits) if hits else None,
            "afterEndSamples": sum(x["afterEndSamples"] for x in r),
        }
    return {
        "summary": counts,
        "rows": rows,
        "controls": controls,
        "transportPilot": "unconfirmed",
        "sources": fingerprints(),
        "pins": PINS,
    }


def check():
    actual = derive()
    need(json.loads(OUT.read_bytes()) == actual)
    return actual


if __name__ == "__main__":
    print(check()["summary"])
