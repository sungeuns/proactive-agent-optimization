"""Same offer and private subscription, four sources in a disconnected store."""

import json
import os
import select
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_shelfbell_compare as compare
from tools import offerwatch_renew_unitbell as stream

from . import catch_renew_cartbell_capture as trial
from . import catch_renew_shelfbell_store as store
from . import catch_renew_unitbell_capture as base
from .catch_renew_cartbell_capture import ROOT, change, launch, need, now, old, wait

FILES = [
    "tools/offerwatch_renew_unitbell.py",
    "tools/offerwatch_renew_unitbell.cjs",
    "optional/catch_renew_shelfbell_capture.py",
    "tools/offerwatch_renew_shelfbell_compare.py",
    "research/catch-renew-shelfbell-plan.ko.md",
]
# Name, prior reservation, next reservation, dwell floor (ms), transit (ms).
SCENES = [
    ("last", 2, 1, 840, 0),
    ("full", 3, 0, 890, 0),
    ("steady", 0, 1, 890, 110),
    ("one", 0, 2, 1020, 110),
    ("empty", 0, 3, 1020, 110),
    ("never", 2, 3, 880, 0),
    ("lastSlow", 2, 0, 920, 125),
    ("fullSlow", 3, 1, 890, 125),
    ("shortOne", 0, 2, 650, 45),
    ("shortEmpty", 0, 3, 650, 45),
    ("neverReverse", 3, 2, 990, 100),
    ("fullAgain", 3, 0, 920, 60),
    ("lastAgain", 2, 1, 920, 60),
    ("short", 0, 2, 200, 165),
]
MODES = ("probe", "first", "repeat", "fast", "back")
CHANNELS = ("html", "api", "cart", "seller")


def rapid(mode):
    return mode in ("probe", "fast", "back")


def reverse(mode):
    return mode in ("back", "repeat")


def plan(mode):
    need(mode in MODES)
    rows = [["base", "idle", 0, 0]]
    scenes = SCENES[4:6] if mode == "probe" else SCENES
    for name, prior, qty, delay, lag in scenes[::-1] if reverse(mode) else scenes:
        if prior:
            rows.append([name, "hold" + str(prior), 0, lag])
        rows.append([name, "queenLow", 0, lag])
        rows.append([name, "hold" + str(qty) if qty else "release", delay, lag])
        rows.append([name, "queenHigh", 1020 if prior else 555, lag])
        if qty:
            rows.append([name, "release", 0, lag])
    rows.append(["end", "idle", 0, 0])
    return rows


def programs():
    code = change(
        base.driver().decode(),
        'format:rapid||i===3?"json":"html",optimistic:!rapid&&i===0,',
        'format:"json",',
    )
    return {
        "prior.py": (ROOT / "tools/offerwatch_renew_quietbell_gate.py").read_bytes(),
        "gate.py": (ROOT / FILES[0]).read_bytes(),
        "unit.cjs": (ROOT / FILES[1]).read_bytes(),
        "host.cjs": code.encode(),
        "screen.py": base.screen(),
    }


def sandbox(folder):
    cmd = trial.sandbox(folder)
    for name, src in programs().items():
        dst = folder / name
        dst.write_bytes(src)
        if name == "screen.py":
            cmd[cmd.index(ROOT / trial.EXTRA[2])] = dst
        if name in ("unit.cjs", "prior.py"):
            i = cmd.index("--remount-ro")
            cmd[i:i] = ["--ro-bind", dst, "/lab/" + name]
    return cmd


def sources():
    return (
        base.sources()
        | store.sources()
        | {p: old.lab.digest((ROOT / p).read_bytes()) for p in FILES}
        | {"shelf-" + k: old.lab.digest(v) for k, v in programs().items()}
    )


class Reader:
    def __init__(self, process):
        self.child = process
        self.part = b""

    def take(self):
        while b"\n" not in self.part:
            need(select.select([self.child.stdout], [], [], 40)[0])
            raw = os.read(self.child.stdout.fileno(), 16384)
            need(raw and len(self.part) < 524288)
            self.part += raw
        line, self.part = self.part.split(b"\n", 1)
        return json.loads(line, object_pairs_hook=old.lab.unique)


def inputs(r):
    return (r["html"], r["api"], stream.fg.raw(r["seller"]).decode())


def hints(r):
    # No source can consult the others or learn the private requested quantity.
    raw = inputs(r)
    outputs = {}
    for i, text in zip((0, 1, 3), raw, strict=True):
        row = compare.read(CHANNELS[i], text, "OW-Q", 1)
        need(row["max"] is not None)
        outputs[i] = ("pair", row["unit"], 4000, min(2, row["max"]))
    return outputs


def fresh(baskets):
    # Labeled upper bound only. Reuse the two independent verification requests.
    one, two = (b["cart"] for b in baskets)
    unit = one - 4000 if one is not None else None
    if unit is None:
        return ("limit", None, None, 0)
    return ("pair", unit, 4000, 2 if two is not None else 1)


def run(agent, shop, receive, m, mode):
    writers = [stream.Publisher(m, "json") for _ in CHANNELS]
    rows = []
    with ExitStack() as control:
        pools = [
            control.enter_context(ThreadPoolExecutor(max_workers=1)) for _ in writers
        ]
        order = list(range(4))
        if reverse(mode):
            order.reverse()
        for item in plan(mode):
            _, op, delay, lag = item
            if rows:
                wait(rows[-1]["store"]["after"] + 1000 * delay)
            row = {"step": item, "packets": [], "ask": now()}
            shop.stdin.write((op + "\n").encode())
            shop.stdin.flush()
            row["pulse"] = receive.take()
            row["heard"] = now()
            proof = row["witness"] = receive.take()
            row["proved"] = now()
            r = row["store"] = receive.take()
            row["received"] = now()
            need(r["op"] == op and r["free"] == proof["free"])
            options = hints(r)
            row["parsed"] = now()
            jobs = []

            def publish(indices, options=options, row=row, lag=lag, jobs=jobs):
                at = stream.fg.clock()
                for i in indices:
                    seq = writers[i].rev + 1
                    body = options[i]
                    packet = writers[i].issue(seq, at, *body)
                    meta = {
                        "i": i,
                        "seq": seq,
                        "source": CHANNELS[i],
                        "body": list(body),
                        "stamp": at,
                        "ready": now(),
                        "bytes": len(packet),
                        "delay": lag,
                    }
                    row["packets"].append(meta)
                    jobs.append(
                        pools[i].submit(
                            trial.send,
                            agent,
                            i,
                            packet,
                            meta["ready"] + 1000 * lag,
                            meta,
                        )
                    )

            if rapid(mode):
                publish(i for i in order if i != 2)
            row["baskets"] = receive.take()
            row["cartReady"] = now()
            options[2] = fresh(row["baskets"])
            publish([2] if rapid(mode) else order)
            for task in jobs:
                task.result()
            rows.append(row)
    return rows


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-shelfbell-{mode}.json"


def measure(mode):
    before = sources()
    with (
        tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as folder,
        launch(store.command(reverse(mode)), {"PATH": "/usr/bin:/bin"}) as shop,
        launch([*sandbox(Path(folder)), mode], {}) as agent,
    ):
        receive = Reader(shop)
        setup = receive.take()
        market = trial.read(agent)["ready"]
        need(setup["ready"])
        rows = run(agent, shop, receive, market, mode)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = receive.take()
        time.sleep(0.36)
        agent.stdin.close()
        result = trial.read(agent)
    old.exact(before, sources())
    return {
        "sources": before,
        "mode": mode,
        "market": market,
        "setup": setup,
        "rows": rows,
        "close": close,
        "trial": result,
    }


if __name__ == "__main__":
    for label in sys.argv[1:]:
        target = path(label)
        need(not target.exists())
        data = measure(label)
        results = data["trial"]["stream"]
        print(
            label,
            results["stats"],
            len(results["batches"]),
            len(results["reviews"]),
            flush=True,
        )
        if label != "probe":
            raw = old.lab.canonical(data)
            with target.open("xb") as f:
                f.write(raw)
            print(label, old.lab.digest(raw), flush=True)
