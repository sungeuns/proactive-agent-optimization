"""Post hoc, exact-time review over the same held-out retail panels."""

import json
import sys
from itertools import product
from pathlib import Path

from tools import offerwatch_catch_detour_steps as steps

from . import catch_detour_history as h
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-detour-steps.json"
PLAN = ROOT / "research/catch-detour-steps-plan.ko.md"
PLAN_SHA = "773251a88df46b2d784bff1ea4c97007d90dabe8976e5c6ce23cbc8ebc7f03f7"
PIN = "8907b66c966a67ecf0487bd4563869163f81bbe246a894a0b6ed4d2a5c7975fb"
METHODS = ("current", "two", "eight", "full", "delta", "short", "steps")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    line = f'PIN = "{PIN}"'.encode()
    need(raw.count(line) == 1)
    return {
        "reader": digest(Path(steps.__file__).read_bytes()),
        "prior": h.PIN,
        "plan": PLAN_SHA,
        "analysis": digest(raw.replace(line, b'PIN = ""')),
        "inputs": h.sources(),
        "study": digest(Path(h.__file__).read_bytes()),
    }


def oracle(rows, cap, after):
    """Full forward scan. No lookahead or assumption about the skipped states."""
    previous = 0
    current = None
    for stamp, amount in rows:
        if amount == 0 or amount > cap:
            current = None
        elif previous > cap:
            current = stamp if stamp > after else None
        previous = amount
    return current


def brute():
    series = cases = 0
    for n in range(1, 8):
        for states in product(range(4), repeat=n):
            series += 1
            rows = list(enumerate(states, 1))
            packet = steps.validate(steps.publish(rows))
            for at in range(n + 1):
                for cap in range(1, 5):
                    need(steps.crossing(packet, cap, at, n) == oracle(rows, cap, at))
                    cases += 1
    return [series, cases]


def blank():
    return {
        "calls": 0,
        "bounds": 0,
        "body": dict.fromkeys(METHODS, 0),
        "http": dict.fromkeys(METHODS, 0),
        "rows": dict.fromkeys(METHODS, 0),
        "largest": dict.fromkeys(METHODS, 0),
        "levels": {
            key: {
                "active": 0,
                "during": 0,
                "won": 0,
                "lost": 0,
                "hits": dict.fromkeys(METHODS, 0),
            }
            for key in h.LEVELS
        },
    }


def visit(out, rows, left, at):
    prior = left[1]
    when = left[0]
    ladder = steps.publish(rows)
    payloads = {
        "current": rows[-1:],
        "two": rows[-2:],
        "eight": rows[-8:],
        "full": rows,
        "delta": rows[prior:],
        "short": ladder[:3],
        "steps": ladder,
    }
    out["calls"] += 1
    for name, packet in payloads.items():
        data = json.dumps(packet, separators=(",", ":")).encode()
        out["body"][name] += len(data)
        out["http"][name] += len(h.http(data, "application/json", 11))
        out["rows"][name] += len(packet)
        out["largest"][name] = max(out["largest"][name], len(packet))
        payloads[name] = json.loads(data)
    decoded = steps.validate(payloads["steps"])
    short = steps.validate(payloads["short"])
    values = {p for _, p in rows if p}
    limits = {1, max(values) + 1} | values | {p - 1 for p in values if p > 1}
    for cap in limits:
        need(steps.crossing(decoded, cap, when, at) == oracle(rows, cap, when))
    out["bounds"] += len(limits)
    for level, discount in h.LEVELS.items():
        estimate = out["levels"][level]
        cap = rows[0][1] - discount
        due = oracle(rows, cap, when)
        estimate["during"] += sum(
            old > cap and 0 < new <= cap
            for (_, old), (_, new) in zip(rows[prior:], rows[prior + 1 :])
        )
        estimate["active"] += due is not None
        decisions = {
            name: oracle(payloads[name], cap, when)
            for name in ("two", "eight", "full", "delta")
        }
        decisions.update(
            current=oracle([rows[prior], payloads["current"][0]], cap, when),
            steps=steps.crossing(decoded, cap, when, at),
            short=steps.crossing(short, cap, when, at),
        )
        need(decisions["steps"] == decisions["delta"] == decisions["full"] == due)
        for name, answer in decisions.items():
            if name != "current":
                need(answer is None or answer == due)
            estimate["hits"][name] += answer is not None and answer == due
        estimate["won"] += due is not None and decisions["two"] is None
        estimate["lost"] += decisions["two"] is not None and decisions["steps"] is None


def measure():
    counts, panels = h.panels()
    out = {str(length): blank() for length in h.LENGTHS}
    for month in h.STARTS[1:]:
        for rows in panels[month]:
            times = [t for t, _ in rows]
            for length in h.LENGTHS:
                for left, _, right in h.timeline(times, h.start_time(month), length):
                    visit(out[str(length)], rows[: right[1] + 1], left, right[0])
    return {"sources": sources(), "counts": counts, "brute": brute(), "outages": out}


def check(doc):
    exact(sources(), doc["sources"])
    prior = h.read()
    previous = h.summed([prior["phases"][m] for m in h.STARTS[1:]])
    exact(doc["counts"], prior["cohorts"])
    exact(
        doc["brute"],
        [
            sum(4**n for n in range(1, 8)),
            sum(4 ** (n + 1) * (n + 1) for n in range(1, 8)),
        ],
    )
    exact(sorted(doc["outages"]), sorted(map(str, h.LENGTHS)))
    for key, stats in doc["outages"].items():
        base = previous["outages"][key]
        h.shape(stats, blank())
        need(stats["calls"] == base["return"]["calls"] == 4 * previous["watches"])
        need(stats["bounds"] >= stats["calls"])
        for name in METHODS:
            need(
                stats["http"][name]
                > stats["body"][name]
                > stats["rows"][name]
                >= stats["calls"]
            )
        for level, details in stats["levels"].items():
            result = base["return"][level]["results"]
            hits = details["hits"]
            need(details["during"] == base["during"][level] >= details["active"])
            need(
                details["active"]
                == result["all"]["hits"]
                == hits["full"]
                == hits["delta"]
                == hits["steps"]
            )
            need(
                hits["two"] == result["two"]["hits"]
                and hits["eight"] == result["eight"]["hits"]
            )
            need(hits["current"] <= result["current"]["hits"])
            need(hits["two"] + details["won"] == hits["steps"] and details["lost"] == 0)
            need(hits["short"] <= hits["steps"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        doc = check(measure())
        with FILE.open("xb") as f:
            f.write(canonical(doc))
    else:
        need(sys.argv[1:] in ([], ["--replay"]))
        doc = read()
        if sys.argv[1:]:
            exact(doc, measure())
    print(doc["brute"], digest(canonical(doc)))
