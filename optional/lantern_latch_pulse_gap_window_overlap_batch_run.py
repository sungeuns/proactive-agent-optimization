"""Single-process, local disk timing probe. No cart access or network calls."""

import json
import platform
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_batch as batch

from . import lantern_latch_pulse_gap_window_overlap_agent as kit
from . import lantern_latch_pulse_gap_window_overlap_batch_feed as feed
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

one = batch.one
PLAN_SHA = "d193e95a4702fb9c0201fd7d62e07d8a7388da2afd7ccf8ce85d3dae837d9a84"
STEM = kit.STEM + "-batch"
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
FILE = ROOT / "results/measured" / (STEM + ".json")
ARMS = ("separate", "indexed", "open", "batch")
PAIRS = ((100, 100), (2000, 1), (2000, 10), (2000, 100), (2000, 2000))


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "source": feed.CREDIT,
        "files": {
            str(p.relative_to(ROOT)): digest(p.read_bytes())
            for p in (
                Path(__file__),
                Path(feed.__file__),
                Path(batch.__file__),
                Path(one.__file__),
                Path(one.merchant.__file__),
                kit.PUBLISHER,
                Path(feed.source.__file__),
                Path(feed.source.field.__file__),
                Path(feed.source.field.source.__file__),
            )
        },
    }


def issue(panel, size, trial):
    series, times, items, caps = feed.samples(panel, size, trial)
    docs = subprocess.check_output(
        [
            "node",
            "-e",
            """
const {publish}=require(process.argv[1]);
const [s,t,items]=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
for (const i of [0,2]) console.log(publish(s,t.slice(i,i+33),items.map(([k,vs])=>[k,vs.slice(i,i+33)])));
""",
            str(kit.PUBLISHER),
        ],
        input=canonical([series, times, items]),
        timeout=15,
    )
    first, last = docs.splitlines()
    users, truth = {}, {}
    for i, ((sku, values), cap) in enumerate(zip(items, caps, strict=True)):
        key = f"a{i:04d}"
        users[key] = {
            "series": series,
            "sku": sku,
            "cap": cap,
            "stop": times[-1] + 3600,
        }
        # Inspect all source observations since enrollment, not the seller summary.
        high = next((times[j] for j in (33, 32) if values[j] > cap), None)
        if values[-1] <= cap and high is not None:
            truth[key] = one.view(
                "review", observed=times[-1], over_at=high, total=values[-1]
            )
    return times[32], times[34], first, last, users, truth


def timed(fn, *args):
    start = time.perf_counter_ns()
    cpu = time.process_time_ns()
    result = fn(*args)
    cpu = time.process_time_ns() - cpu
    return result, [time.perf_counter_ns() - start, cpu]


def cached(raw, at, now):
    snap = batch.Snapshot(raw, at, now)

    def read(data, series, sku, through, clock):
        need(
            raw is data
            and through == at
            and now == clock
            and snap.header["series"] == series
        )
        return {
            "times": snap.header["times"],
            "stamp": snap.header["stamp"],
            "points": snap.points(sku),
        }

    return read


def persistent(db, op, now, at, raw):
    # Same original state blob, read, transition, and commit. Connections stay open.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM watch WHERE schema_id=? AND length(state)<=4096",
            (one.VERSION,),
        ).fetchone()
        need(row is not None)
        state = json.loads(row[0])
        updated, reply = one.step(state, op, now, at, raw)
        if updated != state:
            db.execute(
                "UPDATE watch SET state=? WHERE schema_id=?",
                (one.encode(updated), one.VERSION),
            )
    return reply


class Runner:
    def __init__(self, arm, users, root):
        self.arm = arm
        self.users = users
        self.root = root
        self.paths = {tag: root / (tag + ".db") for tag in users}
        self.opened = {}

    def prepare(self, stack):
        if self.arm == "open":
            for tag, path in self.paths.items():
                db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)
                stack.callback(db.close)
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA secure_delete=ON")
                self.opened[tag] = db

    def call(self, op, now, at, raw=None, keys=None):
        if keys == []:
            return {}
        if self.arm == "batch":
            return batch.handle(
                self.root / "group.db",
                op,
                now,
                at,
                raw,
                self.users if op == "init" else None,
                keys,
            )
        with ExitStack() as stack:
            if self.arm != "separate" and raw is not None:
                stack.enter_context(
                    patch.object(one, "observation", cached(raw, at, now))
                )
            out = {}
            for tag in self.users if keys is None else keys:
                if self.opened:
                    out[tag] = persistent(self.opened[tag], op, now, at, raw)
                else:
                    out[tag] = one.handle(
                        self.paths[tag],
                        op,
                        now,
                        at,
                        raw,
                        self.users[tag] if op == "init" else None,
                    )
            return out


def trial(arm, root, users, truth, data):
    start, end, first, last = data
    root.mkdir()
    reader = Runner(arm, users, root)
    initial, init = timed(reader.call, "init", start, start, first)
    exact(initial, dict.fromkeys(users, one.view("started", through=start)))
    with ExitStack() as stack:
        reader.prepare(stack)

        def visit():
            advance = reader.call("sync", end + 1, end, last)
            keys = [tag for tag, v in advance.items() if v["pending"]]
            tickets = reader.call("take", end + 2, end, None, keys) if keys else {}
            return advance, tickets

        (updated, reviews), elapsed = timed(visit)
        exact(
            updated,
            {
                tag: one.view("advanced", through=end, pending=tag in truth)
                for tag in users
            },
        )
        exact(reviews, truth)
        repeated, replay = timed(reader.call, "sync", end + 3, end, last)
        exact(
            repeated,
            dict.fromkeys(users, one.view("replay", through=end, pending=False)),
        )
        empty = reader.call("take", end + 3, end, None, list(truth))
        exact(empty, dict.fromkeys(truth, one.view("empty")))
    files = list(root.iterdir())
    need(
        len(files) == (1 if arm == "batch" else len(users))
        and all(f.suffix == ".db" for f in files)
    )
    return {
        "init": init,
        "visit": elapsed,
        "replay": replay,
        "db": sum(p.stat().st_size for p in files),
        "digest": digest(canonical(reviews)),
    }


def settings(root):
    db = sqlite3.connect(root / "settings.db")
    try:
        out = {
            key: db.execute("PRAGMA " + key).fetchone()[0]
            for key in ("page_size", "journal_mode", "synchronous")
        }
    finally:
        db.close()
    need(out["synchronous"] >= 2 and out["journal_mode"] == "delete")
    return out | {
        "sqlite": sqlite3.sqlite_version,
        "python": platform.python_version(),
        "os": platform.system(),
        "arch": platform.machine(),
    }


def measure():
    doc = {"sources": sources(), "cases": []}
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        storage = Path(tmp)
        doc["environment"] = settings(storage)
        diesel = feed.fuel()
        for rep in range(6):
            for label, panel in (("diesel", diesel), ("example", None)):
                tables = {size: issue(panel, size, rep) for size in (100, 2000)}
                for size, n in PAIRS:
                    t0, t1, before, now, configs, expected = tables[size]
                    users = dict(list(configs.items())[:n])
                    truth = {k: v for k, v in expected.items() if k in users}
                    meta = {
                        "panel": label,
                        "round": rep,
                        "size": size,
                        "n": n,
                        "end": t1,
                        "price_sheets": [[len(b), digest(b)] for b in (before, now)],
                        "reviews": len(truth),
                        "expected": digest(canonical(truth)),
                    }
                    offset = (rep + PAIRS.index((size, n)) + (label == "example")) % 4
                    order = ARMS[offset:] + ARMS[:offset] if n < 2000 else ("batch",)
                    row = meta | {"order": order, "methods": {}}
                    for arm in order:
                        with TemporaryDirectory(dir=storage) as folder:
                            row["methods"][arm] = trial(
                                arm,
                                Path(folder) / arm,
                                users,
                                truth,
                                (t0, t1, before, now),
                            )
                    doc["cases"].append(row)
                    print(
                        label,
                        rep,
                        size,
                        n,
                        len(truth),
                        [
                            round(row["methods"][arm]["visit"][0] / 1e6, 1)
                            for arm in ARMS
                            if arm in order
                        ],
                        flush=True,
                    )
    exact(sources(), doc["sources"])
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as target:
        target.write(raw)
    print(len(raw), digest(raw))
