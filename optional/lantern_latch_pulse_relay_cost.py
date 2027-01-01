"""Measure local SQLite work on 128 independent private files. No sleeps or sends."""

import argparse
import hashlib
import json
import sqlite3
import tempfile
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tools import lantern_latch_pulse_relay as relay
from tools.sale_times import require, unique

p, live, wake = relay.p, relay.live, relay.wake
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/lantern-latch-pulse-relay-cost.json"
PLAN = ROOT / "research/lantern-latch-pulse-relay-cost-plan.ko.md"
PLAN_SHA = "bbeb3f906290e0579d92e0b8cd794cab847a7db08d5d3cb9470e38f2c5c720bd"
FIRST_PIN = "240627b36533f149dc35d65f21ed09f5d8a28364c26be6da8fe596b5e01878b0"
RELAY_SHA = "44cd7d6a25c2255e65b741bc3025d4ecddfadb2b2b4396b9eb43752960ef728c"
PREFIX_SHA = "9c081efa5617936d191fb4dd0af4aa4a3c46174659e2b299046b5cd9ec7374c6"
ADDENDUM_SHA = "5a7330385819024f19a63d5d6d8d02c3efd66c4fc4ba73d10aeeda00c2360068"
PIN = "9ed9b9a0522069278d18246b3715eb49566d2a9702c3429a2658bfacc85f255b"
SERIES = "Cafe"
DEVICES = 128
ARMS = ("follow", "shared", "relay")
FOLLOW_UP = ("shared", "relay", "fresh")
DOWNSTREAM = ("startup", "signal", "timer", "retry")
PHASES = ("registration", "publish", *DOWNSTREAM)
GROUPS = {"downstream": DOWNSTREAM, "all": PHASES}
FIELDS = (
    "source_opens",
    "device_opens",
    "requests",
    "follows",
    "pending_rows",
    "fresh_origins",
)
# Coffee, tea, and a common accessory price offset in thousands of KRW.
EDITS = (
    (102, 72, 0),
    (102, 72, -1),
    (102, 72, -2),
    (99, 72, -1),
    (98, 72, -2),
    (102, 72, 0),
    (102, 72, -1),
    (102, 72, -2),
    (102, 69, -2),
    (102, 69, -1),
    (102, 68, -2),
    (102, 72, 0),
    (102, 72, -1),
    (102, 72, -2),
    (102, 72, -3),
    (99, 69, -3),
    (98, 69, -2),
    (102, 72, 0),
    (102, 72, -1),
    (102, 72, -2),
    (102, 72, -3),
)


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def caps(slot):
    if slot <= 8:
        return {"COFFEE": 100000}
    if slot <= 12:
        return {"TEA": 70000}
    if slot <= 16:
        return {"COFFEE": 100000, "TEA": 70000}
    if slot <= 32:
        return {"COFFEE": 105000}
    if slot <= 48:
        return {"TEA": 75000}
    if slot <= 80:
        return {"COFFEE": 90000}
    return {f"EXTRA{slot % 8}": 30000}


def catalog(coffee, tea, offset):
    return {"COFFEE": coffee * 1000, "TEA": tea * 1000} | {
        f"EXTRA{i}": (40 + i + offset) * 1000 for i in range(8)
    }


def sheet(prices, epoch):
    stamp = datetime.fromtimestamp(epoch, UTC).isoformat()
    return (
        "id,price,shipping,availability,observed_at\n"
        + "".join(
            f"{k},{v} KRW,KR:::0 KRW,in_stock,{stamp}\n" for k, v in prices.items()
        )
    ).encode()


def oracle(boards, limits):
    """Use every adjacent pair independently of the device's pending rows."""
    answers = defaultdict(set)
    for edit in range(1, len(boards)):
        old, new = boards[edit - 1 : edit + 1]
        for slot, items in enumerate(limits, 1):
            for sku, cap in items.items():
                if new[sku] <= cap < old[sku]:
                    event = (edit, "signal")
                    if edit == 8:
                        event = (9, "timer")
                    elif edit == 3 and slot == 1:
                        event = (edit, "retry")
                    answers[event].add((slot, sku, edit + 1))
    return dict(answers)


class MeasuredConnection(sqlite3.Connection):
    """Account for rows changed by the real SQLite statements, including cleanup."""

    def close(self):
        self.counter[self.field] += self.total_changes
        super().close()


class Trial:
    def __init__(self, folder, mode, *, follow_up=False):
        self.mode = mode
        self.follow_up = follow_up
        self.factory = relay.Relay
        if self.mode == "fresh":
            from tools.lantern_latch_pulse_fresh import FreshRelay

            self.factory = FreshRelay
        self.source = folder / "source.db"
        self.paths = [folder / f"watch-{i}.db" for i in range(1, DEVICES + 1)]
        self.limits = [caps(i) for i in range(1, DEVICES + 1)]
        self.boards = [catalog(*edit) for edit in EDITS]
        first = int(time.time()) - len(EDITS)
        self.sheets = [sheet(b, first + i) for i, b in enumerate(self.boards)]
        self.expected = oracle(self.boards, self.limits)
        self.received = set()
        self.fields = FIELDS + (("source_rows", "device_rows") if follow_up else ())
        self.counts = {phase: dict.fromkeys(self.fields, 0) for phase in PHASES}
        self.elapsed = dict.fromkeys(PHASES, 0)
        self.host = None
        self.tick = 0
        self.phase = "registration"
        self.source_uri = self.source.as_uri() + "?mode=rw"
        self.connect = sqlite3.connect

    def count_connection(self, database, *args, **kwargs):
        if self.follow_up:
            kwargs["factory"] = MeasuredConnection
        connection = self.connect(database, *args, **kwargs)
        # The first registration connection builds the source in a temporary
        # file. All subsequent source opens use its final read/write URI.
        counter = self.counts[self.phase]
        initial = self.phase == "registration" and not counter["source_opens"]
        role = "source" if initial or database == self.source_uri else "device"
        counter[role + "_opens"] += 1
        if self.follow_up:
            connection.counter, connection.field = counter, role + "_rows"
        return connection

    def measure(self, phase, action, *args):
        self.phase = phase
        start = time.perf_counter_ns()
        response = action(*args)
        self.elapsed[phase] += time.perf_counter_ns() - start
        return response

    def register(self):
        require(wake.publish(self.source, SERIES, self.sheets[0]) == b"")
        for path, limits in zip(self.paths, self.limits, strict=True):
            require(not live.enroll(path, self.source, SERIES, limits)["pending"])

    def dispatch(self, phase, edit):
        retry = phase == "retry"
        if self.mode in ("relay", "fresh"):
            if phase == "startup":
                self.host = self.factory(self.source, SERIES, self.paths, retry=5)
            msg = (
                self.host.retry_due(self.tick + 5)
                if retry
                else self.host.scan(phase, self.tick)
            )
            slots = msg["slots"] if msg else []
        elif retry:
            # Generous broadcast control with perfect knowledge of the lost receipt.
            slots = [1] if edit == 3 else []
        else:
            slots = range(1, DEVICES + 1)
        shared = self.mode == "shared"
        if slots and shared:
            state = live._snapshot(self.source, SERIES, live.AGE_MS)
        replies = {}
        for slot in slots:
            if slot == 1 and edit == 3 and phase == "signal":
                continue
            path = self.paths[slot - 1]
            replies[slot] = (
                live._apply(path, state, SERIES, live.AGE_MS)
                if shared
                else live.follow(path, self.source, SERIES)
            )
        return len(slots), replies

    def check(self, phase, edit, count, replies):
        stats = self.counts[phase]
        stats["requests"] += count
        stats["follows"] += len(replies)
        fresh = set()
        for slot, result in replies.items():
            require(not result["may_display"] and not result["unknown"])
            require(result["through"] == edit + 1)
            for key, line in result["pending"].items():
                require(line["through"] == edit + 1)
                require(
                    line["total"]
                    == self.boards[edit][key]
                    <= self.limits[slot - 1][key]
                )
                stats["pending_rows"] += 1
                token = (slot, key, line["origin"])
                if token not in self.received:
                    fresh.add(token)
        require(fresh == self.expected.get((edit, phase), set()))
        self.received.update(fresh)
        stats["fresh_origins"] += len(fresh)

    def check_in(self, reason, edit):
        self.tick += 10
        for phase in (reason, "retry"):
            result = self.measure(phase, self.dispatch, phase, edit)
            self.check(phase, edit, *result)

    def inspect_pending(self):
        # Diagnostic only. These files have not all advanced to the latest price.
        files = rows = 0
        for slot, path in enumerate(self.paths, 1):
            with p.locked(path, "agent") as data:
                files += bool(data["pending"])
                for k, line in data["pending"].items():
                    require((slot, k, line["origin"]) in self.received)
                    require(self.boards[-1][k] > self.limits[slot - 1][k])
                    rows += 1
        return {"pending_files": files, "outdated_rows": rows}

    def run(self):
        drops = 0
        with patch.object(p.sqlite3, "connect", self.count_connection):
            self.measure("registration", self.register)
            self.check_in("startup", 0)
            for edit in range(1, len(self.boards)):
                signal = self.measure(
                    "publish", wake.publish, self.source, SERIES, self.sheets[edit]
                )
                previous, current = self.boards[edit - 1 : edit + 1]
                down = any(current[k] < v for k, v in previous.items())
                require(signal == (b"!" if down else b""))
                drops += down
                if signal and edit != 8:
                    self.check_in("signal", edit)
                if edit in (9, 20):
                    self.check_in("timer", edit)
        require(self.received == set().union(*self.expected.values()))
        for key, phases in GROUPS.items():
            self.counts[key] = {
                name: sum(self.counts[k][name] for k in phases) for name in self.fields
            }
            self.elapsed[key] = sum(self.elapsed[k] for k in phases)
        return {
            "drop_edits": drops,
            "phases": self.counts,
            "final": self.inspect_pending(),
        }, self.elapsed


def run(mode, *, follow_up=False):
    with tempfile.TemporaryDirectory() as folder:
        return Trial(Path(folder).resolve(), mode, follow_up=follow_up).run()


def rotations(arms):
    return tuple(arms[i:] + arms[:i] for i in range(len(arms)))


def experiment(follow_up):
    arms = FOLLOW_UP if follow_up else ARMS
    extra = {}
    if follow_up:
        from tools import lantern_latch_pulse_fresh

        extra["fresh_sha256"] = hashlib.sha256(
            Path(lantern_latch_pulse_fresh.__file__).read_bytes()
        ).hexdigest()
        # The CLI after Relay changed between runs. The measured class did not.
        prefix = Path(relay.__file__).read_bytes().partition(b"def collect(")[0]
        extra["relay_prefix_sha256"] = hashlib.sha256(prefix).hexdigest()
    counts = {}
    trials = []
    for order in rotations(arms):
        elapsed = {}
        for mode in order:
            measured, elapsed[mode] = run(mode, follow_up=follow_up)
            require(measured == counts.setdefault(mode, measured))
        trials.append({"order": list(order), "ns": elapsed})
    middle = {
        mode: {key: median(t["ns"][mode][key] for t in trials) for key in GROUPS}
        for mode in arms
    }
    return {
        **extra,
        "plan_sha256": ADDENDUM_SHA if follow_up else PLAN_SHA,
        "relay_sha256": hashlib.sha256(Path(relay.__file__).read_bytes()).hexdigest(),
        "devices": DEVICES,
        "edits": len(EDITS) - 1,
        "counts": counts,
        "timings": {"trials": trials, "median_ns": middle},
    }


def numbers(row, keys, minimum=0):
    require(set(row) == set(keys))
    require(all(type(v) is int and v >= minimum for v in row.values()))


def check_counts(mode, stats, follow_up):
    require(set(stats) == {"drop_edits", "phases", "final"})
    require(stats["drop_edits"] == 16)
    phases = stats["phases"]
    require(set(phases) == set(PHASES) | set(GROUPS))
    fields = FIELDS + (("source_rows", "device_rows") if follow_up else ())
    for row in phases.values():
        numbers(row, fields)
        if follow_up:
            require(row["device_rows"] <= row["device_opens"])
            require(row["source_rows"] <= row["source_opens"])
        require(
            row["requests"] >= row["follows"] and row["device_opens"] >= row["follows"]
        )
        require(row["pending_rows"] >= row["fresh_origins"])
    for group, members in GROUPS.items():
        for k in fields:
            require(phases[group][k] == sum(phases[x][k] for x in members))
    require(phases["registration"]["source_opens"] == DEVICES + 1)
    require(phases["registration"]["device_opens"] == DEVICES)
    require(phases["publish"]["source_opens"] == 2 * (len(EDITS) - 1))
    require(phases["publish"]["device_opens"] == 0)
    require([phases[k]["fresh_origins"] for k in DOWNSTREAM] == [0, 31, 8, 1])
    out = phases["downstream"]
    require(out["requests"] == out["follows"] + 1)
    require(out["fresh_origins"] == 40)
    numbers(stats["final"], ("pending_files", "outdated_rows"))
    require(
        stats["final"]["pending_files"]
        <= stats["final"]["outdated_rows"]
        <= out["pending_rows"]
    )
    if follow_up:
        require(phases["registration"]["device_rows"] == DEVICES)
        require(phases["all"]["source_rows"] == len(EDITS))
    if mode in ("relay", "fresh"):
        require(out["follows"] == 36)
        require(phases["startup"]["device_opens"] == DEVICES)
        require(phases["timer"]["device_opens"] >= 2 * DEVICES)
    else:
        require(out["follows"] == out["device_opens"] == 18 * DEVICES)
        require(out["source_opens"] == (out["follows"] if mode == "follow" else 19))
        require(stats["final"]["outdated_rows"] == 0)


def check_experiment(doc, follow_up):
    arms = FOLLOW_UP if follow_up else ARMS
    keys = {"plan_sha256", "relay_sha256", "devices", "edits", "counts", "timings"}
    if follow_up:
        keys.add("fresh_sha256")
        keys.add("relay_prefix_sha256")
        require(doc["relay_prefix_sha256"] == PREFIX_SHA)
        require(len(doc["fresh_sha256"]) == 64)
    require(set(doc) == keys)
    require(doc["plan_sha256"] == (ADDENDUM_SHA if follow_up else PLAN_SHA))
    require(len(doc["relay_sha256"]) == 64)
    require(doc["devices"] == DEVICES and doc["edits"] == len(EDITS) - 1)
    require(set(doc["counts"]) == set(arms))
    for mode, stats in doc["counts"].items():
        check_counts(mode, stats, follow_up)
    times = doc["timings"]
    require(set(times) == {"trials", "median_ns"})
    trials = times["trials"]
    require(len(trials) == len(arms))
    for trial, order in zip(trials, rotations(arms), strict=True):
        require(trial["order"] == list(order) and set(trial["ns"]) == set(arms))
        for row in trial["ns"].values():
            numbers(row, (*PHASES, *GROUPS), 1)
            for key, phases in GROUPS.items():
                require(row[key] == sum(row[k] for k in phases))
    require(set(times["median_ns"]) == set(arms))
    for mode, mid in times["median_ns"].items():
        numbers(mid, GROUPS, 1)
        for group in GROUPS:
            require(mid[group] == median(trial["ns"][mode][group] for trial in trials))
    return doc


def first(doc):
    return {k: v for k, v in doc.items() if k != "fresh"}


def validate(doc):
    plan = PLAN.read_bytes()
    require(
        hashlib.sha256(
            plan.partition("\n## 첫 측정 후 추가한 대조".encode())[0]
        ).hexdigest()
        == PLAN_SHA
    )
    require(hashlib.sha256(plan).hexdigest() == ADDENDUM_SHA)
    check_experiment(first(doc), False)
    check_experiment(doc["fresh"], True)
    second = doc["fresh"]["counts"]
    require(second["fresh"]["final"] == {"pending_files": 0, "outdated_rows": 0})
    for phase, counters in second["relay"]["phases"].items():
        require(
            all(
                second["fresh"]["phases"][phase][key] == counters[key] for key in FIELDS
            )
        )
    for mode in ("relay", "shared"):
        old = doc["counts"][mode]
        new = doc["fresh"]["counts"][mode]
        require(old["final"] == new["final"])
        for k, row in old["phases"].items():
            require(all(new["phases"][k][key] == v for key, v in row.items()))
    return doc


def report():
    return experiment(False) | {"fresh": experiment(True)}


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(canonical(doc) == raw)
    require(hashlib.sha256(canonical(first(doc))).hexdigest() == FIRST_PIN)
    require(doc["relay_sha256"] == RELAY_SHA)
    return validate(doc)


def verify(saved, observed):
    """Only structural counters have to repeat. Each timing set is checked separately."""
    validate(observed)
    require(observed["counts"] == saved["counts"])
    require(observed["fresh"]["counts"] == saved["fresh"]["counts"])


def describe(doc):
    print("relay", doc["relay_sha256"])
    for mode in FOLLOW_UP if "fresh_sha256" in doc else ARMS:
        row = doc["counts"][mode]
        work = row["phases"]["downstream"]
        mid = doc["timings"]["median_ns"][mode]
        print(
            mode,
            "new",
            work["fresh_origins"],
            "device calls",
            work["follows"],
            "downstream opens",
            work["source_opens"] + work["device_opens"],
            "device row changes",
            work.get("device_rows", "unmeasured"),
            "median ms downstream/all",
            round(mid["downstream"] / 1e6, 2),
            round(mid["all"] / 1e6, 2),
            "outdated pending rows",
            row["final"]["outdated_rows"],
        )
    if "fresh" in doc:
        print("Follow-up")
        describe(doc["fresh"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    describe(saved)
    if args.replay:
        fresh = report()
        verify(saved, fresh)
        print("Replay")
        describe(fresh)
