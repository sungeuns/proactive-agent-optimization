"""Marginal HTTP/2 traffic when the first private check produces a public proof."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from unittest.mock import patch

from . import catch_renew_dropwave_demand as d

ROOT = d.ROOT
OUT = ROOT / "results/catch-renew-dropwave-reach.json"
PLAN = ROOT / "research/catch-renew-dropwave-reach-plan.ko.md"
WIRE = ROOT / "results/measured/catch-renew-dropwave-wire.json"
WIRE_PIN = "8c2bdd5d761ca2d20399dd53ee0c717e3d66045f93bc6cdf617bf42b770ccca7"
PIN = "233057e9e1505475f400a9640f8975c8cf8b0d5db59d0edb6eeec14d8c3825ab"
need = d.need


def policy(out, n, arrivals):
    m = len(arrivals)
    need(m <= n)
    out.update(drops=1, watchers=n, eligible=m, empty=int(not m), unwatched=int(not n))
    if not m:
        out["silentConnections"] += n
        return
    before = sum(x < arrivals[0] + 9 for x in arrivals)
    out["peak"] = max(out["peak"], m)
    out["hundreds"] += m >= 100
    for label, delay, use in (
        ("wave", 9, True),
        ("plus10", 19, True),
        ("plus50", 59, True),
        ("two", 9, before >= 2),
        ("five", 9, n >= 5),
    ):
        if not use:
            continue
        sent = sum(x < arrivals[0] + delay for x in arrivals)
        out[label + "Frames"] += 1
        out[label + "Push"] += n
        out[label + "Idle"] += n - m
        out[label + "Asked"] += sent
        out[label + "Saved"] += m - sent


def capture(folder):
    groups = {
        tag: {str(rate): Counter() for rate in d.RATES}
        for tag in ("cosmetics", "november", "other")
    }
    original = d.wave

    def observe(b, active, key, t, old, new, extra):
        original(b, active, key, t, old, new, extra)
        rows = [
            (
                part,
                int.from_bytes(sha256(f"{key}/{t}/{user}".encode()).digest()[:8], "big")
                % 301
                if old > cap >= new
                else None,
            )
            for user, (_, cap, part) in active.items()
        ]
        for rate in d.RATES:
            watchers = [delay for part, delay in rows if part < rate]
            arrivals = sorted(t for t in watchers if t is not None)
            for tag in ("cosmetics", d.cohort("cosmetics")(t)):
                policy(groups[tag][str(rate)], len(watchers), arrivals)

    with patch.object(d, "wave", observe):
        audit = {}
        result = d.replay("cosmetics", d.timeline(folder, "cosmetics", audit))
    prev = d.frozen()
    need(all(result[k] == prev["markets"][k] for k in result))
    return {
        "base": d.PIN,
        "wire": WIRE_PIN,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "groups": groups,
    }


PLAN_PIN = "74202bed38b9e155e6ca46c6e45775b749f8a41e9a37af65d37725c548775136"
POLICIES = ("wave", "plus10", "plus50", "two", "five")
COSTS = {"html": (437, 146, 112), "number-short": (277, 60, 26)}


def price(rows, shape):
    """Fit common base, request and pushed line using matched 2-digit revisions."""
    book = {r["rev"]: r for r in rows if r["shape"] == shape}

    def total(i):
        r = book[i]
        need(r["count"] == 100)
        return r["rx"] + r["tx"]

    base = total(19) // 100
    direct = (total(17) - 100 * base) // 4
    push = (total(16) - 100 * base - direct) // 100
    for rev in (10, 12, 14, 15, 16, 17, 19, 21, 28, 30, 32, 33, 34, 35, 37, 39):
        r = book[rev]
        sent = 100 if r["mode"] == "wave" and r["requests"] else 0
        need(total(rev) == 100 * base + r["requests"] * direct + sent * push)
    return base, direct, push


def wire():
    if WIRE.is_file():
        raw = WIRE.read_bytes()
        need(sha256(raw).hexdigest() == WIRE_PIN)
        rows = json.loads(raw)["rows"]
        need({name: price(rows, name) for name in COSTS} == COSTS)
    return COSTS


def transfer(row, method, tariff):
    r = Counter(row)
    base, req, push = tariff
    live = r["watchers"] * base + r["eligible"] * req
    return live, live + r[method + "Push"] * push - r[method + "Saved"] * req


def verify(data):
    need(
        data["base"] == d.PIN and data["wire"] == WIRE_PIN and data["plan"] == PLAN_PIN
    )
    if PLAN.exists():
        need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    wire()
    original = d.frozen()["markets"]
    groups = data["groups"]
    need(set(groups) == {"cosmetics", "november", "other"})
    for label, records in groups.items():
        need(set(records) == set(map(str, d.RATES)))
        prev = 0
        for rate in map(str, d.RATES):
            r = Counter(records[rate])
            o = original[label]["model"][rate]
            need(all(type(n) is int and n >= 0 for n in r.values()))
            need(r["drops"] == original[label]["base"]["down"])
            need(
                r["empty"] == o["counts"]["empty"]
                and r["eligible"] == o["counts"]["requests"]
            )
            need(r["unwatched"] <= r["empty"])
            need(r["hundreds"] == o["counts"].get("hundreds", 0))
            need(r["peak"] == o["counts"]["peak"])
            need(r["waveFrames"] == r["drops"] - r["empty"] == o["ms"]["9"]["fresh"])
            need(prev <= r["watchers"] == r["wavePush"] + r["silentConnections"])
            prev = r["watchers"]
            need(r["eligible"] == r["waveSaved"] + r["waveAsked"])
            need(r["waveSaved"] >= r["plus10Saved"] >= r["plus50Saved"])
            for method in POLICIES:
                need(r[method + "Frames"] <= r[method + "Asked"] <= r["eligible"])
                need(
                    r[method + "Saved"] + r[method + "Asked"] + r[method + "Idle"]
                    == r[method + "Push"]
                    <= r["wavePush"]
                )
            need(
                r["twoAsked"] >= 2 * r["twoFrames"]
                and r["fivePush"] >= 5 * r["fiveFrames"]
            )
            if label == "cosmetics":
                for k, v in r.items():
                    a, b = (groups[y][rate].get(k, 0) for y in ("november", "other"))
                    need(v == (max(a, b) if k == "peak" else a + b))
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=d.Path, metavar="COSMETICS_FOLDER")
    args = parser.parse_args()
    data = frozen()
    if args.raw:
        need(capture(args.raw) == data)
    print(
        "market pct mode keep_requests saved pushes off_target html_delta short_delta"
    )
    for market, records in data["groups"].items():
        for pct, x in records.items():
            r = Counter(x)
            for method in POLICIES:
                delta = [
                    b - a
                    for a, b in (
                        transfer(r, method, tariff) for tariff in COSTS.values()
                    )
                ]
                print(
                    market,
                    pct,
                    method,
                    r["eligible"],
                    r[method + "Saved"],
                    r[method + "Push"],
                    r[method + "Idle"],
                    *delta,
                )


if __name__ == "__main__":
    main()
