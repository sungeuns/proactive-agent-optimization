"""Offline start evidence from the same received current and previous prices."""

import argparse
import json
from itertools import chain

from tools.sale_times import require, unique

from . import lantern_latch_pulse_spare_ab as ab
from . import lantern_latch_pulse_spare_union_screen as screen

q, f = ab.q, ab.f
STEM = f.STEM + "-origin"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = q.BASE / f"{STEM}.json"
PLAN_SHA = "ab7d8f31d75ec2d7c3d152cd97bb37b20cb641dbcc1d1d1d36a6342c78ae0f1e"
PIN = "d430deb675a04fcb0da90e748c4626b4ce33be8746c0000e45ed9b8f2bfc740a"
CREDIT = ab.CREDIT | {
    "changes": "Reused synchronized price series for offline origin inference under incomplete observations. No notification or user data."
}
ARMS = ("current", "pair", "union", "guarded", "tail4")
KEYS = tuple(map(str, range(20)))
COUNTS = ("groups", "episodes", "reachable", "unreachable", "sent", "received")
METRICS = (
    "found",
    "exact_proof",
    "unproven",
    "avoidable",
    "missed",
    "duplicates",
    "wrong",
    "bytes",
)


def infer(saved, previous, current, cap, after, t):
    """A missing key means no evidence. None means a recheck with unknown start."""
    require(after < t and (t - after != 1 or saved == previous))
    out = {}
    if current <= cap:
        if saved > cap:
            out["current"] = t if t == after + 1 else None
        if previous > cap:
            out["pair"] = out["union"] = out["guarded"] = t
        elif saved > cap:
            out["union"] = None
            out["guarded"] = t - 1 if t == after + 2 else None
    return out


def pixels():
    """Regrade original-deadline hits without modifying the display record."""
    doc = screen.read()
    grade = screen.grade(doc)["arms"]["union_int"]
    proven = extra = timely = 0
    for case in doc["cases"]:
        steps = case["steps"]
        t = len(steps)
        boards = [
            {k: sum(v[:2]) for k, v in s["edit"][1]["items"].items()} for s in steps
        ]
        received = []
        for n in (1, t):
            step = steps[n - 1]
            edit = step["edit"][1]
            raw = screen.body(
                boards[:n],
                "union_int",
                int(n > 1),
                [],
                [],
                edit["at"] // 1000 * 1000,
                edit["until"],
            )
            require(q.digest(raw) == step["wire"]["union_int"]["sha256"])
            received.append(screen.ab.run.decode("pair_int", n, raw[16:]))
        saved = received[0][1]
        previous, current = received[1]
        for _, sku, actual in screen.ab.timely(case, "union_int"):
            hit = infer(saved[sku], previous[sku], current[sku], screen.lab.s.CAP, 1, t)
            require("guarded" in hit and hit["guarded"] in (None, actual))
            timely += 1
            proven += hit["union"] is not None
            extra += hit["guarded"] is not None and hit["union"] is None
    require(timely == grade["original_deadline"] and proven == grade["proven_start"])
    return {
        "pin": screen.PIN,
        "eligible": grade["eligible"],
        "timely": timely,
        "union_proven": proven,
        "guarded_proven": proven + extra,
        "raw": grade["raw"],
    }


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {k: dict.fromkeys(METRICS, 0) for k in ARMS}
    }


def packets(rows):
    window = f.tail.Window(10, 4)
    frames = {}
    sizes = dict.fromkeys(ARMS, 0)
    for t, now in enumerate(rows, 1):
        history = window.push(t, now)
        if t <= 5:
            continue
        header = f.sparse.stamp(t, t + 1)
        current = f.sparse.totals(t, now)
        values = tuple(chain.from_iterable(zip(rows[t - 2], now, strict=True)))
        pair = b"P" + f.sparse.totals(t, values)[1:]
        full = history or bytes(f.resume._header(t, 10, 4, 0))
        for arm, body in zip(ARMS, (current, pair, pair, pair, full), strict=True):
            sizes[arm] += len(header) + len(body)
        latest = tuple(f.sparse.unpack(t, KEYS[:10], current).values())
        parts = tuple(f.sparse.unpack(t, KEYS, b"T" + pair[1:]).values())
        require(latest == parts[1::2] == now and parts[::2] == rows[t - 2])
        frames[t] = parts[::2], latest, full
    return frames, sizes


def score(results, rows, caps, index):
    frames, sizes = packets(rows)
    episodes, active = f.field.truth(tuple(zip(*rows, strict=True)), caps)
    ticks = ab.policy.TICKS
    masks = {"all": (), "tenth": ticks[index % 10 :: 10], "burst": range(10, 15)}
    for name, mask in masks.items():
        times = [t for t in ticks if t not in mask]
        reachable = {(i, start) for (i, t), start in active.items() if t not in mask}
        row = results[name]
        f.add(
            row,
            {
                "groups": 1,
                "episodes": len(episodes),
                "reachable": len(reachable),
                "unreachable": len(episodes) - len(reachable),
                "sent": 20,
                "received": len(times),
            },
        )
        seen = {k: set() for k in ARMS}
        after = 5
        saved = rows[4]
        for t in times:
            previous, now, full = frames[t]
            history = f.resume.match(t, caps, full, t - 4)
            for i, cap in enumerate(caps):
                hits = infer(saved[i], previous[i], now[i], cap, after, t)
                if i in history:
                    start, value = history[i]
                    require(now[i] == value)
                    if start > after:
                        hits["tail4"] = start
                for arm, proof in hits.items():
                    actual = active.get((i, t))
                    token = (i, actual)
                    metrics = row["arms"][arm]
                    metrics["wrong"] += int(
                        token not in reachable or proof not in (None, actual)
                    )
                    metrics["duplicates"] += token in seen[arm]
                    require(not metrics["wrong"] and not metrics["duplicates"])
                    seen[arm].add(token)
                    metrics["exact_proof"] += proof is not None
                    metrics["unproven"] += proof is None
            saved, after = now, t
        require(seen["current"] | seen["pair"] == seen["union"] == seen["guarded"])
        for arm, events in seen.items():
            f.add(
                row["arms"][arm],
                {
                    "found": len(events),
                    "avoidable": len(reachable - events),
                    "missed": len(episodes) - len(events),
                    "bytes": sizes[arm],
                },
            )


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    doc = {"credit": CREDIT, "plan": PLAN_SHA, "screen": pixels(), "panels": {}}
    for name, source in ab.PANELS.items():
        _, samples = f.blocks(*source)
        results = {k: blank() for k in ab.TIMINGS}
        for index, (rows, caps) in enumerate(samples):
            score(results, rows, caps, index)
        doc["panels"][name] = results
    check(doc)
    return doc


def totals(doc, name):
    result = blank()
    for panel in doc["panels"].values():
        row = panel[name]
        f.add(result, {k: row[k] for k in COUNTS})
        for arm, metrics in row["arms"].items():
            f.add(result["arms"][arm], metrics)
    return result


def check(doc):
    require(doc.keys() == {"credit", "plan", "panels", "screen"})
    require(
        doc["credit"] == CREDIT
        and doc["plan"] == PLAN_SHA == q.digest(PLAN.read_bytes())
    )
    require(doc["screen"] == pixels() and doc["panels"].keys() == ab.PANELS.keys())
    reference = ab.read()["panels"]
    for k, panel in doc["panels"].items():
        source = reference[k]["result"]
        require(panel.keys() == set(ab.TIMINGS))
        for name, row in panel.items():
            require(
                row.keys() == blank().keys()
                and all(type(row[k]) is int and row[k] >= 0 for k in COUNTS)
            )
            require(
                row["groups"] == source["groups"]
                and row["episodes"] == source["episodes"]
            )
            require(row["episodes"] == row["unreachable"] + row["reachable"])
            require(
                row["sent"] == row["groups"] * 20
                and row["received"]
                == row["groups"] * {"all": 20, "tenth": 18, "burst": 15}[name]
            )
            arms = row["arms"]
            require(arms.keys() == set(ARMS))
            for arm, m in arms.items():
                require(
                    m.keys() == set(METRICS)
                    and all(type(v) is int and v >= 0 for v in m.values())
                )
                require(
                    m["found"]
                    == m["exact_proof"] + m["unproven"]
                    == row["reachable"] - m["avoidable"]
                )
                require(
                    m["missed"] == row["episodes"] - m["found"]
                    and m["wrong"] == m["duplicates"] == 0
                )
                require(
                    m["bytes"] == panel["all"]["arms"][arm]["bytes"] >= row["sent"] * 16
                )
                if name == "all":
                    require(m["exact_proof"] == row["episodes"])
            require(
                arms["guarded"]["found"]
                == arms["union"]["found"]
                >= max(arms[k]["found"] for k in ("current", "pair"))
            )
            require(
                arms["guarded"]["exact_proof"]
                >= arms["union"]["exact_proof"]
                == arms["pair"]["found"]
            )
            require(arms["tail4"]["unproven"] == arms["pair"]["unproven"] == 0)
            require(
                arms["guarded"]["bytes"]
                == arms["union"]["bytes"]
                == arms["pair"]["bytes"]
            )
            if name == "tenth":
                require(
                    arms["guarded"]["exact_proof"]
                    == arms["tail4"]["exact_proof"]
                    == row["reachable"]
                )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = read()
    if parser.parse_args().replay:
        require(measure() == doc)
    print(doc["screen"])
    for key in ab.TIMINGS:
        print(key, totals(doc, key))
