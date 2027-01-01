"""Unseen store suffixes from the same historical dates. Offline only."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import catch_renew_week as week

check, encode, sha = week.check, week.encode, week.sha
base = Path(__file__).resolve().parents[1]
root = base / "artifacts/renew-deeper"
out = base / "results/measured/catch-renew-deeper.json"
plan = base / "research/catch-renew-deeper-plan.ko.md"
PIN = "8cffe48c1a4f9dc71bc5e45339d8eef0b19bc360898bb97ab80fabea85174249"
RESULT = "e415429f3d7a71da5f7c079cf3c32f1df16a3d46ecd0ed4a249f4cfff8a60fc3"


def parse(lines, skip):
    panels = defaultdict(dict)
    seen = set()
    flags = Counter()
    for index, line in enumerate(lines):
        r = json.loads(line)
        place, key = r["store"], r["productId"]
        ident = (place, key)
        if ident in seen:
            panels[place].pop(key, None)
            flags["duplicate"] += 1
            continue
        seen.add(ident)
        if index < skip and place != 1002:
            flags["earlier"] += 1
            continue
        label = week.m.e.classify(r)
        flags[label] += 1
        if label in ("normal", "discount"):
            panels[place][key] = (
                r["price"] if label == "discount" else -r["price"],
                None,
            )
    return dict(panels), dict(flags)


def load(record):
    from compression import zstd

    a = (week.m.e.DATA / record["file"]).read_bytes()
    b = (root / (record["file"] + "2")).read_bytes()
    check(len(b) == 1048576 and len(a) == 524288 and sha(a) == record["sha256"])

    def read(blob):
        body = zstd.ZstdDecompressor().decompress(blob, max_length=96 * 1024**2)
        check(len(body) < 96 * 1024**2)
        return body.split(b"\n")[:-1]

    cut = len(read(a))
    rows = read(a + b)
    panels, flags = parse(rows, cut)
    check(len(panels.get(1002, {})) >= record["used"])
    info = {
        "day": record["day"],
        "file": record["file"] + "2",
        "url": record["url"],
        "sha256": sha(b),
        "cut": cut,
        "rows": len(rows),
        "flags": flags,
        "usable": {str(k): len(v) for k, v in sorted(panels.items())},
    }
    return info, panels


def overlap(a, b):
    result = Counter()
    for left, right in zip(a, b, strict=True):
        for key, (p, _) in left.items():
            if key not in right:
                result["absent"] += 1
                continue
            q = right[key][0]
            result["matched"] += 1
            result["price"] += int(abs(p) != abs(q))
            result["status"] += int((p > 0) != (q > 0))
            result["either"] += int(p != q)
    return dict(result)


def replay():
    check(sha(plan.read_bytes()) == PIN)
    history = week.verify()
    _, records, _ = week.m.inputs()["wool22"]
    days = [date.fromisoformat(x["day"]) for x in records]
    meta, panels = [], []
    for r in records:
        d, prices = load(r)
        meta.append(d)
        panels.append(prices)
    stores = sorted(
        set.intersection(
            *[{k for k, v in p.items() if k != 1002 and len(v) >= 500} for p in panels]
        )
    )
    scores = {}
    main = [z[1002] for z in panels]
    for shop in stores:
        series = [p[shop] for p in panels]
        groups, counts = week.prepare(series, days, True)
        scores[str(shop)] = {
            "overlap": overlap(series, main),
            **week.score(groups, counts, history["rolling"]),
        }
    return {
        "plan": PIN,
        "week": week.RESULT,
        "range": [524288, 1572863],
        "inputs": meta,
        "samples": scores,
    }


def verify():
    data = out.read_bytes()
    check(sha(data) == RESULT and sha(plan.read_bytes()) == PIN)
    doc = json.loads(data)
    check(encode(doc) == data and doc["plan"] == PIN and doc["week"] == week.RESULT)
    check(doc["range"] == [524288, 1572863] and len(doc["inputs"]) == 22)
    check([x["day"] for x in doc["inputs"]] == list(week.m.e.DATES[6:]))
    selected = set.intersection(
        *[
            {k for k, v in p["usable"].items() if v >= 500 and k != "1002"}
            for p in doc["inputs"]
        ]
    )
    check(set(doc["samples"]) == selected)
    for key, s in doc["samples"].items():
        c = s["counts"]
        check(sum(c[k] for k in week.STATUS) == c["events"])
        o = s["overlap"]
        check(
            o.get("absent", 0) + o["matched"]
            == sum(v["usable"][key] for v in doc["inputs"])
        )
        check(0 <= max(o["price"], o["status"]) <= o["either"] <= o["matched"])
        for k, b in s["budgets"].items():
            check(b["visits"] == c["lists"] * int(k))
            for arms in b["schedules"].values():
                for arm, r in arms.items():
                    check(
                        r["hit"] + r["miss"] == c["events"]
                        and 0 <= r["timely"] <= r["hit"]
                    )
                    check(
                        r["hit"] - b["schedules"]["uniform"][arm]["hit"]
                        == r["gain"] - r["loss"]
                    )
                    check(
                        r["closed"] <= c["closed"]
                        and r["closed"] + r["final"] + r["open"] == r["hit"]
                    )
                    if arm.endswith("_one"):
                        check(r["picks"] <= b["visits"])
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(doc) == encode(replay()))
    for key, s in doc["samples"].items():
        print(
            key,
            s["counts"]["events"],
            s["budgets"]["2"]["schedules"]["weekday"]["seller"]["hit"],
        )
