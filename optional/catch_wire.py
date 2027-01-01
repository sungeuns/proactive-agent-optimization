"""Reproduce matching judgments across two publishers and three offline agents."""

import argparse
import itertools
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from statistics import median

from tools import offerwatch_catch_wire as api
from tools.lantern_latch_pulse_gap_window_overlap_run import decode, encode, need
from tools.offerwatch_catch_inbox import client

from . import catch_totals as retail
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest

PLAN = "1324dfb63fbdf596a46b80a32c517133adcf4fca366fa1aee90d5234b0fd69bb"
PIN = "e8cbefcb7be64fedebcda2758d2a4cac9678e1d22cb3f7a2c57b7c5c7b42ab41"
FILE = ROOT / "results/measured/catch-wire.json"
GO = "tools/catch-reader.go"
NODE = "docs/catch-reader.js"
SELLER = "docs/catch-seller.js"
BENCH = "optional/catch_wire_bench.cjs"
CAP = 100000
WATCH = {"series": "Store", "sku": "BOOK", "cap": CAP, "stop": 9999999999}
EMPTY = {"status": "empty"}


def sources():
    need(digest((ROOT / "research/catch-wire-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    files = [
        GO,
        NODE,
        SELLER,
        BENCH,
        "pilot/catch-wire.md",
        "pilot/catch-vectors.json",
        "tools/offerwatch_catch_wire.py",
        "tools/offerwatch_catch_inbox.py",
        "tools/lantern_latch_pulse_gap_window_overlap_run.py",
        "results/measured/catch-preview.json",
    ]
    return retail.sources() | {
        "plan": PLAN,
        "analysis": digest(code.replace(marker, b'PIN = ""')),
        "files": {k: digest((ROOT / k).read_bytes()) for k in files},
        "changes": "Hourly integers replayed in memory. Aggregate counts only. No personal activity, checkout or delivery.",
    }


class Trial:
    """Require exact seller bytes and full agent replies before scoring."""

    def __init__(self, go):
        self.commands = {"seller": [["node", SELLER]], "agent": [["node", NODE], [go]]}
        self.batches = {role: [] for role in self.commands}
        self.counts = Counter()

    def flush(self, role):
        batch = self.batches[role]
        if not batch:
            return
        payload = b"".join(k + b"\n" for k, v in batch)
        for cmd in self.commands[role]:
            raw = subprocess.run(
                cmd,
                cwd=ROOT,
                input=payload,
                capture_output=True,
                check=True,
                timeout=100,
            )
            need(not raw.stderr and raw.stdout.endswith(b"\n"))
            for (_, expected), line in zip(
                batch, raw.stdout[:-1].split(b"\n"), strict=True
            ):
                if role == "agent":
                    line = encode(decode(line))
                need(line == expected)
        batch.clear()

    def check(self, role, call, want):
        obj = encode(call)
        actual = api.answer(role, obj)
        need(actual == want)
        self.batches[role].append((obj, actual))
        self.counts[role] += 1
        if len(self.batches[role]) >= 4096:
            self.flush(role)

    def body(self, tables, series="Store", pinned=None):
        body = client.publish("run", series, tables)
        if pinned is not None:
            need(pinned.encode() == body)
        self.check("seller", {"series": series, "tables": tables}, body)
        return body.decode()

    def agent(self, events, expect, watch=WATCH):
        self.check(
            "agent",
            {"watch": watch, "events": events},
            encode(
                {
                    "status": "ok",
                    "results": [{"status": k} if type(k) is str else k for k in expect],
                }
            ),
        )


def fixtures(trial):
    counts = {}
    for role in api.ROLES:
        rows = api.vectors(role)
        counts[role] = len(rows)
        for row in rows:
            exp = row["expected"]
            trial.check(
                role, row["input"], exp.encode() if type(exp) is str else encode(exp)
            )
    # Exercise both sides of the product limit in addition to the small vectors.
    tables = [
        [k, {f"B{i:04}": 999999999999 if k < 8 else 1 for i in range(2000)}]
        for k in range(1, 9)
    ]
    a = trial.body(tables[:1])
    b = trial.body(tables)
    trial.agent(
        [["sync", 1, 1, a], ["sync", 8, 8, b], ["take", 8, 8]],
        ["stored", "stored", ticket(8, 7, 1)],
        WATCH | {"sku": "B1999"},
    )
    tables[-1][1]["Extra"] = 1
    trial.check("seller", {"series": "Store", "tables": tables}, api.REJECT)
    trial.check(
        "agent",
        {"watch": WATCH, "events": [["sync", 8, 8, b[:-2] + ',["Extra",[1]]]]']]},
        api.REJECT,
    )
    return counts | {"large_bytes": len(b)}


def ticket(end, over, amount):
    return {"status": "review", "total": amount, "observed": end, "over_at": over}


def board(price):
    return {"BOOK": price} if price else {}


def grid(trial):
    # Ground truth from the uninterrupted sequence. Compute the last active
    # crossing without reading any seller suffix or consulting a reader.
    totals = {}
    for depth in (3, 4, 5):
        row = Counter(calls=0, possible=0, found=0, missed=0)
        for p in itertools.product((0, 99000, 100000, 120000), repeat=5):
            times = [(i + 1) * 1800 for i in range(5)]
            tables = [[t, board(price)] for t, price in zip(times, p, strict=True)]
            bodies = [
                trial.body(tables[max(0, i - depth + 1) : i + 1]) for i in range(5)
            ]
            for subset in itertools.product((False, True), repeat=3):
                row["calls"] += 1
                events, replies = [], []
                previous = None
                for i, online in enumerate([True, *subset, True]):
                    if not online:
                        continue
                    t = times[i]
                    reply = EMPTY
                    if previous is not None and p[previous] and 0 < p[i] <= CAP:
                        j = i
                        while j > previous and 0 < p[j] <= CAP:
                            j -= 1
                        if p[j] > CAP:
                            row["possible"] += 1
                            if i - previous < depth:
                                row["found"] += 1
                                reply = ticket(t, times[j], p[i])
                            else:
                                row["missed"] += 1
                    events.extend(
                        [
                            ["sync", t, t, bodies[i]],
                            ["peek", t, t],
                            ["take", t, t],
                            ["take", t, t],
                        ]
                    )
                    replies.extend(["stored", reply, reply, EMPTY])
                    previous = i
                trial.agent(events, replies)
        totals[str(depth)] = dict(row)
    return totals


def shop(trial):
    from . import catch_preview as preview

    doc = preview.read()
    preview.grade(doc)
    totals = Counter()
    for row in doc["cases"]:
        events, tables = [], []
        for i, step in enumerate(row["steps"]):
            t = step["edit"][1]["at"] // 1000
            body = step["visit"]["public"][1]["run"]
            prices = {key: values[-1] for key, values in decode(body.encode())[3]}
            tables.append([t, prices])
            trial.body(tables, "Coast", body)
            if i != 1:
                events.append(["sync", t, t, body])
        watch = WATCH | {"sku": preview.SKU, "series": "Coast", "stop": t + 120}
        pending = preview.review(tables, "early_run")
        outcome = ticket(t, pending["over_at"], pending["total"]) if pending else EMPTY
        trial.agent(
            events + [["peek", t, t], ["take", t, t], ["take", t, t]],
            ["stored", "stored", outcome, outcome, EMPTY],
            watch,
        )
        totals[outcome["status"]] += 1
    return dict(totals)


def current(mode, tables, watch):
    old = None
    user = watch | {"mode": mode, "wait": True}
    for seq in (tables[:1], tables):
        t = seq[-1][0]
        body = client.publish(mode, "Store", seq)
        old, _ = api.submit(old, user, ["sync", t, t, body.decode()])
    _, reply = api.submit(old, user, ["take", t, t])
    return reply["status"] == "review"


def window(trial, prices, cap):
    # Index of last over-budget observation preceding the *active* low run.
    high = None
    for i, amount in enumerate(prices):
        if not amount:
            high = None
        elif amount > cap:
            high = i
    eligible = high is not None and high < 3
    expected = eligible and bool(prices[0])
    tables = [[(i + 1) * 3600, board(p)] for i, p in enumerate(prices)]
    watch = WATCH | {"cap": cap}
    a, b = trial.body(tables[:1]), trial.body(tables)
    reply = ticket(14400, 3600 * (high + 1), prices[3]) if expected else EMPTY
    trial.agent(
        [
            ["sync", 3600, 3600, a],
            ["sync", 14400, 14400, b],
            ["take", 14400, 14400],
            ["take", 14400, 14400],
        ],
        ["stored", "stored", reply, EMPTY],
        watch,
    )
    html = current("html", tables, watch)
    need(
        html
        == current("json", tables, watch)
        == (prices[0] > cap and 0 < prices[3] <= cap)
    )
    return eligible, expected, html, high


def historical(trial, shops):
    counter = Counter(
        {
            k: 0
            for k in (
                "pairs",
                "affected",
                "entries",
                "windows",
                "active",
                "still",
                "different",
                "first_missing",
                "history",
                "current_valid",
                "current_unsupported",
            )
        }
    )
    shapes = {str(k): [0, 0] for k in (1, 8, 32, 128)}
    for shop_rows in shops:
        affected = 0
        for cap, p in shop_rows:
            counter["pairs"] += 1
            entries = [
                i for i in range(2, len(p)) if p[i - 1] > cap and 0 < p[i] <= cap
            ]
            affected += bool(entries)
            counter["entries"] += len(entries)
            for i in entries:
                for j in range(max(1, i - 3), min(i, len(p) - 3)):
                    active, hit, current_hit, high = window(trial, p[j : j + 4], cap)
                    counter["windows"] += 1
                    counter["active"] += active
                    counter["still"] += active and j + high + 1 == i
                    counter["different"] += active and j + high + 1 != i
                    counter["first_missing"] += active and not p[j]
                    counter["history"] += hit
                    counter["current_valid"] += current_hit and active
                    counter["current_unsupported"] += current_hit and not active
        counter["affected"] += affected
        for k, bins in shapes.items():
            bins[0] += len(shop_rows) >= int(k)
            bins[1] += affected >= int(k)
    return dict(counter) | {"shops_at_least": shapes}


def run():
    with tempfile.TemporaryDirectory() as tmp:
        go = Path(tmp) / "agent"
        subprocess.run(
            ["go", "build", "-o", go, GO],
            check=True,
            cwd=ROOT,
            env=dict(os.environ, GOCACHE=str(Path(tmp) / "cache")),
            timeout=180,
        )
        trial = Trial(go)
        result = {
            "vectors": fixtures(trial),
            "shop": shop(trial),
            "synthetic": grid(trial),
        }
        for year in retail.MEMBERS:
            _, shops = retail.load(year)
            result[str(year)] = historical(trial, shops)
        for role in api.ROLES:
            trial.flush(role)
        return result | {"comparisons": dict(trial.counts)}


def measure():
    return decode(subprocess.check_output(["node", BENCH], cwd=ROOT, timeout=120))


def check(doc):
    exact(doc["sources"], sources())
    r = doc["replay"]
    exact(r["vectors"]["seller"], 10)
    exact(r["vectors"]["agent"], 29)
    need(r["vectors"]["large_bytes"] > 200000)
    exact(r["shop"], {"review": 11, "empty": 1})
    for s in r["synthetic"].values():
        need(
            s["calls"] == 8192
            and 0 < s["found"] <= s["possible"]
            and s["possible"] == s["found"] + s["missed"]
        )
    need(r["synthetic"]["5"]["missed"] == 0)
    windows = 0
    for year, n in (("2014", 35830), ("2015", 13732)):
        p = r[year]
        need(p["pairs"] == n and p["affected"] <= p["entries"] <= p["windows"])
        need(p["current_valid"] <= p["history"] <= p["active"] <= p["windows"])
        need(
            p["history"] + p["first_missing"]
            == p["active"]
            == p["still"] + p["different"]
        )
        windows += p["windows"]
    exact(
        r["comparisons"],
        {
            "agent": 29 + 2 + 12 + 3 * 8192 + windows,
            "seller": 10 + 3 + 36 + 3 * 5120 + 2 * windows,
        },
    )
    timings = doc["timing"]["rows"]
    for row, (n, k) in zip(
        timings, itertools.product((200, 2000), (1, 8, 32, 128)), strict=True
    ):
        exact(
            [row["products"], row["watches"], row["reviews"], row["bytes"]],
            [n, k, (k + 1) // 2, 53 * n + 72],
        )
        for key in ("per_watch_us", "shared_us"):
            v = row[key]
            need(len(v) == 7 and all(type(x) is int and x > 0 for x in v))
    return doc


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = decode(raw)
    need(canonical(doc) == raw)
    return check(doc)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc["replay"])
    print(doc["replay"]["comparisons"])
    timing = measure() if args.measure else doc["timing"]
    check(doc | {"timing": timing})
    for r in timing["rows"]:
        a, b = (median(r[k]) for k in ("per_watch_us", "shared_us"))
        print(r["products"], r["watches"], a, b, round(a / b, 2))


if __name__ == "__main__":
    main()
