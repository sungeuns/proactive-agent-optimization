"""Offline fault injection and independent audit for observed sale evidence."""

import argparse
import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from tools import offerwatch_renew_cursor as db

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-cursor.json"
PINS = {
    "research/catch-renew-cursor-plan.ko.md": "1a1efc3c6b7e0cacc9e1cbd2d99f379c4b9302b0980cff40b91496b7dd505441",
    "results/measured/catch-renew-saves-partial.json": "8768ca69adfe0d5f0f803003b01068f4e61b9e86eb40c11bb7ff17df4bc74fd2",
    "results/measured/catch-renew-saves-total.json": "3d4906eb8a310190473254221686a2b3a3ee9c119b9fcc65557327d69cb02f67",
}
RESULT_SHA = "489d303d8c2deb6ca7039fe66c30d0044f2b330e3fc416b4c9c9ef423a8d03c2"
GROUPS = ("partial", "total")
STAGES = [
    step + ":" + edge
    for step in ("base", "patch", "intent", "inbox", "ack")
    for edge in ("before", "after")
]
SEQUENCES = ["".join(seq) for size in range(1, 5) for seq in product("AB", repeat=size)]
DELAYS = ("absent", "recorded", "5000", "8000", "9000", "9599", "9600", "9601")
STOP = 73
check = db.need


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    for path, pin in PINS.items():
        check(digest((ROOT / path).read_bytes()) == pin)
    tool = "tools/offerwatch_renew_cursor.py"
    return PINS | {tool: digest((ROOT / tool).read_bytes())}


class Input:
    def __init__(self, group):
        check(group in GROUPS)
        self.group = group
        name = f"results/measured/catch-renew-saves-{group}.json"
        raw = (ROOT / name).read_bytes()
        check(digest(raw) == PINS[name])
        doc = json.loads(raw)
        trial = doc["trial"]
        read = [r for r in trial["reads"]["merge"] if r[0] != "quote"]
        check([row[0] for row in read] == ["read", "read", "merge"])
        self.first, self.base, self.patch = [r[-1] for r in read]
        self.start, self.btime, self.at = [r[1] for r in read]
        self.due = trial["cases"][1]["due"]
        self.end = self.base[2]
        self.since = trial["records"]["merge"][0][2]["since"]
        e = [
            row[2]["event"] for row in trial["records"]["merge"] if row[0] == "checked"
        ][1]
        self.tail = e["accepted"] - self.at
        check(
            self.end - self.due == 9600 and self.due - trial["cases"][0]["due"] == 47000
        )
        check(self.base[1:3] == self.patch[1:3] and self.btime <= self.at < self.end)
        self.skus = [r[0] for r in self.first[-1]]
        self.truth = []
        self.units = []
        for i in (0, 1):
            _, kind, _, _, proof, observed = doc["observations"][4 * i + 1]
            check(kind == "normal")
            prices = {row[0]: row[1] for row in doc["observations"][4 * i + 2][-1]}
            self.units.append(prices)
            table = {}
            for (sku, stamp, price), row in zip(proof, observed, strict=True):
                check(sku == row[0])
                if not row[2]:
                    check(price == row[1] and price > prices[sku])
                    table[sku] = stamp
            check(len(table) == 5)
            self.truth.append(table)
        check(
            set(self.truth[0]) == set(self.skus[2:7])
            and set(self.truth[1]) == set(self.skus[:5])
        )
        check(
            all(
                self.first[1] < stamp < self.base[1] for stamp in self.truth[1].values()
            )
        )


@contextmanager
def session(f, policy="witness", *, seed=True, cutoff=None):
    with TemporaryDirectory(prefix="ow-cursor-") as folder:
        c = db.create(folder, f.group, f.skus, cutoff or f.since, policy)
        if seed:
            check(c.receive(f.first, f.start) == "stored")
            check(c.post(f.start, consent=True) == "stored")
            check(c.post(f.start, consent=True) == "closed")
        yield c


def grade(c, f):
    """Observe the receiver, independently of the agent's local acknowledgement."""
    previous = set()
    rounds = [[], []]
    for rev, at, ticket in c.receipts():
        i = [f.first[1], f.base[1]].index(rev)
        check(ticket["rev"] == rev and ticket["end"] == [f.first[2], f.end][i])
        check(rev <= ticket["made"] <= at < ticket["end"])
        rows = ticket["items"]
        check(0 < len(rows) <= 5 and len({x[1] for x in rows}) == len(rows))
        for unit, sku, stamp, normal in rows:
            check(unit == f.units[i][sku] and normal == 120000)
            check(stamp == (f.truth[0] | (f.truth[1] if i else {}))[sku])
            rounds[i].append((sku, stamp))
    results = []
    for i, rows in enumerate(rounds):
        hits = sum(f.truth[i].get(k) == t for k, t in rows)
        reused = sum(row in previous for row in rows)
        results.append([hits, 5 - hits, len(rows) - hits, reused])
        previous.update(rows)
    return results


def both(c, f):
    check(c.receive(f.base, f.btime) == "stored")
    check(c.receive(f.patch, f.at) == "stored")


def controls(f):
    result = {}
    for policy in db.POLICIES:
        with session(f, policy) as c:
            both(c, f)
            check(c.post(f.at, consent=True) == "stored")
            check(c.post(f.at + 1, consent=True) == "closed")
            result[policy] = grade(c, f)
    for k, cutoff in (("missed", None), ("restart_from_prior_revision", f.first[1])):
        with session(f, seed=False, cutoff=cutoff) as c:
            both(c, f)
            state = c.inspect()
            retained = sum(state["known"][s][0] == t for s, t in f.truth[0].items())
            check(c.post(f.at, consent=True) == "stored")
            result[k] = grade(c, f)
    result["first_remaining"] = retained
    result["first_overwritten"] = len(f.truth[0]) - retained
    return result


def elapsed(start):
    return max(1, (perf_counter_ns() - start) // 1000)


def sequences(f, timers):
    records = {}
    for seq in SEQUENCES:
        scores = []
        for buffer in (False, True):
            with session(f) as c:
                base = False
                for i, letter in enumerate(seq):
                    at = f.at + i
                    if not buffer and not base and letter == "A":
                        continue
                    response = f.base if letter == "B" else f.patch
                    tick = perf_counter_ns()
                    state = c.receive(response, at)
                    if buffer:
                        timers["ingest_" + state].append(elapsed(tick))
                    check(state in ("stored", "duplicate"))
                    base = base or letter == "B"
                at = f.at + 10
                check(c.receive(f.first, at) in ("old", "expired", "duplicate"))
                tick = perf_counter_ns()
                label = c.post(at, consent=True, partial=True)
                if buffer and label == "stored":
                    timers["local_accept"].append(elapsed(tick))
                before = c.receipts()
                c.post(at + 1, consent=True, partial=True)
                check(c.receipts() == before)
                first, second = grade(c, f)
                check(first == [5, 0, 0, 0] and second[2:] == [0, 0])
                if not base:
                    check(second[0] == 0)
                scores.append(second[0])
        records[seq] = scores
    return records


def delays(f):
    records = {}
    for key in DELAYS:
        at = (
            f.at
            if key == "recorded"
            else f.end - 1
            if key == "absent"
            else f.due + int(key)
        )
        check(at >= f.at)
        counts = []
        for immediate in (True, False):
            with session(f) as c:
                c.receive(f.base, f.btime)
                c.post(f.btime, consent=True, partial=immediate)
                if key != "absent":
                    c.receive(f.patch, at)
                c.post(at, consent=True, partial=True)
                _, second = grade(c, f)
                check(second[2:] == [0, 0])
                counts.append(second[0])
        records[key] = {
            "offset": at - f.due,
            "early": counts[0],
            "wait": counts[1],
            "wait_with_recorded_tail": counts[1] if at + f.tail < f.end else 0,
        }
    return {"tail": f.tail, "cases": records}


def child(folder, group, stage, late, recover):
    f = Input(group)
    if not recover:

        def kill(point):
            if point == stage:
                os._exit(STOP)

        c = db.Cursor(folder, group, kill)
        both(c, f)
        c.post(f.at, consent=True)
        raise RuntimeError("missed crash site")
    c = db.Cursor(folder, group)
    at = f.end if late else f.at + 250
    tick = perf_counter_ns()
    state = c.inspect()
    uncertain = bool(state["intent"])
    retained = len(db.effective(state)) if state["rev"] == f.base[1] else 0
    if uncertain:
        check(c.post(at, consent=True) == "uncertain")
        outcome = c.post(at, consent=True, readback=True)
    else:
        c.receive(f.base, at)
        c.receive(f.patch, at)
        outcome = c.post(at, consent=True)
    wall = elapsed(tick)
    check(c.inspect()["intent"] is None)
    print(json.dumps([outcome, uncertain, wall, retained]))


RUNNER = "from optional.catch_renew_cursor import child; import json,sys; child(*json.load(sys.stdin))"


def crashes(f, timers):
    records = {}
    for stage in STAGES:
        pair = []
        for late in (False, True):
            with session(f) as c:
                proc = [sys.executable, "-B", "-S", "-c", RUNNER]
                for recover in (False, True):
                    args = [str(c.folder), f.group, stage, late, recover]
                    tick = perf_counter_ns()
                    p = subprocess.run(
                        proc,
                        input=db.pack(args).encode(),
                        cwd=ROOT,
                        timeout=12,
                        check=False,
                        stdout=subprocess.PIPE,
                    )
                    timers["restart" if recover else "killed"].append(elapsed(tick))
                    if not recover:
                        check(p.returncode == STOP)
                        # Reading agent.db here would itself repair SQLite's hot journal.
                        # Inspect only the separate receiver, leaving the agent to the next process.
                        with db.opened(c.folder, db.INBOX) as box:
                            before = (
                                box.execute("SELECT count(*) FROM received").fetchone()[
                                    0
                                ]
                                - 1
                            )
                    else:
                        check(p.returncode == 0)
                        outcome, unknown, wall, retained = json.loads(p.stdout)
                        timers["resume_logic"].append(wall)
                first, second = grade(c, f)
                check(first == [5, 0, 0, 0] and second[2:] == [0, 0])
                prior = c.receipts()
                c.post(f.end if late else f.at + 300, consent=True)
                check(c.receipts() == prior)
                pair.append([before, unknown, outcome, second[0], retained])
        records[stage] = pair
    return records


def unresponsive(f):
    records = {}
    for failed in ("receiver_down", "lost_reply"):
        pair = []
        for late in (False, True):
            with session(f) as c:
                both(c, f)
                outcome = c.post(
                    f.at,
                    consent=True,
                    available=failed != "receiver_down",
                    lose_reply=failed == "lost_reply",
                )
                check(
                    outcome
                    == ("unavailable" if failed == "receiver_down" else "uncertain")
                )
                before = grade(c, f)[1][0]
                for t in (f.at + 1, f.at + 2):
                    check(c.post(t, consent=True) == "uncertain")
                check(grade(c, f)[1][0] == before)
                answer = c.post(
                    f.end if late else f.at + 250, consent=True, readback=True
                )
                after = grade(c, f)[1]
                check(after[2:] == [0, 0] and c.inspect()["intent"] is None)
                pair.append([before, answer, after[0]])
        records[failed] = pair
    return records


def stats(samples):
    seq = sorted(samples)
    return {
        "samples": samples,
        "p50": seq[(len(seq) - 1) // 2],
        "p95": seq[math.ceil(0.95 * len(seq)) - 1],
        "max": seq[-1],
    }


def run():
    data = {
        "sources": sources(),
        "groups": {},
        "columns": ["matched", "missed", "outside", "used_again"],
    }
    timers = {
        key: []
        for key in (
            "ingest_stored",
            "ingest_duplicate",
            "local_accept",
            "killed",
            "restart",
            "resume_logic",
        )
    }
    for k in GROUPS:
        f = Input(k)
        data["groups"][k] = {
            "controls": controls(f),
            "order": sequences(f, timers),
            "delay": delays(f),
            "stops": crashes(f, timers),
            "failures": unresponsive(f),
        }
    data["wall_us"] = {k: stats(t) for k, t in timers.items()}
    data["runtime"] = {
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
    }
    return data


def audit(data):
    """Expected results from input opportunities, not the receiver's ranking code."""
    check(data["sources"] == sources() and set(data["groups"]) == set(GROUPS))
    check(data["columns"] == ["matched", "missed", "outside", "used_again"])
    ok = [5, 0, 0, 0]
    missed = [0, 5, 0, 0]
    for group in GROUPS:
        d = data["groups"][group]
        fallback = 2 if group == "partial" else 0
        check(
            d["controls"]
            == {
                "page": [ok, [3, 2, 2, 2]],
                "once": [ok, [2, 3, 0, 0]],
                "witness": [ok, ok],
                "missed": [missed, [3, 2, 2, 0]],
                "restart_from_prior_revision": [missed, ok],
                "first_remaining": 2,
                "first_overwritten": 3,
            }
        )
        check(set(d["order"]) == set(SEQUENCES))
        for name, row in d["order"].items():
            stay = fallback if "B" in name else 0
            check(
                row
                == [5 if "BA" in name else stay, 5 if set(name) == {"A", "B"} else stay]
            )
        check(set(d["delay"]["cases"]) == set(DELAYS))
        tail, offset = (1665, 69) if group == "partial" else (1551, 68)
        check(d["delay"]["tail"] == tail)
        for key, row in d["delay"]["cases"].items():
            t = offset if key == "recorded" else 9599 if key == "absent" else int(key)
            wait = fallback if key == "absent" else 5 if t < 9600 else 0
            check(
                row
                == {
                    "offset": t,
                    "early": fallback or wait,
                    "wait": wait,
                    "wait_with_recorded_tail": wait if t + tail < 9600 else 0,
                }
            )
        check(set(d["stops"]) == set(STAGES))
        for i, stage in enumerate(STAGES):
            persisted = int(i >= 7)
            unknown = 5 <= i <= 8
            saved = 0 if i == 0 else (3 if group == "partial" else 0) if i < 3 else 8
            when_live = "stored" if i < 7 else "proven" if i < 9 else "closed"
            at_end = "closed" if i == 9 else "expired" if i < 7 else "proven"
            check(
                d["stops"][stage]
                == [
                    [persisted, unknown, when_live, 5, saved],
                    [persisted, unknown, at_end, 5 * persisted, saved],
                ]
            )
        check(
            d["failures"]
            == {
                "receiver_down": [[0, "stored", 5], [0, "expired", 0]],
                "lost_reply": [[5, "proven", 5], [5, "proven", 5]],
            }
        )
    lengths = {
        "ingest_stored": 104,
        "ingest_duplicate": 92,
        "local_accept": 48,
        "killed": 40,
        "restart": 40,
        "resume_logic": 40,
    }
    check(set(data["wall_us"]) == set(lengths))
    for name, size in lengths.items():
        row = data["wall_us"][name]
        values = row["samples"]
        check(len(values) == size and all(type(x) is int and x > 0 for x in values))
        check(stats(values) == row)
    check(
        all(
            a <= b
            for a, b in zip(
                data["wall_us"]["resume_logic"]["samples"],
                data["wall_us"]["restart"]["samples"],
                strict=True,
            )
        )
    )
    return data


def verify():
    raw = OUT.read_bytes()
    check(digest(raw) == RESULT_SHA)
    return audit(json.loads(raw))


def main():
    cli = argparse.ArgumentParser()
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.write:
        data = audit(run())
        raw = (db.pack(data) + "\n").encode()
        with OUT.open("xb") as target:
            target.write(raw)
        print(digest(raw))
    else:
        data = verify()
        if args.replay:
            repeated = audit(run())
            check(repeated["groups"] == data["groups"])
    for name, group in data["groups"].items():
        print(
            name,
            "order full restoration",
            [sum(row[i] == 5 for row in group["order"].values()) for i in (0, 1)],
        )
        print(
            "stops live/expired",
            [sum(row[i][3] == 5 for row in group["stops"].values()) for i in (0, 1)],
        )
    for label, row in data["wall_us"].items():
        print(
            label,
            len(row["samples"]),
            "p50,p95,max (us)",
            row["p50"],
            row["p95"],
            row["max"],
        )


if __name__ == "__main__":
    main()
