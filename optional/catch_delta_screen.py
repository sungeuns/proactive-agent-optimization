"""Isolated native pixels and offline SQLite replay for a returning buyer."""

import base64
import hashlib
import json
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_catch_delta as delta

from . import catch_bridge_run as bridge
from . import catch_signal_screen as screen

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-delta-screen.json"
PLAN = ROOT / "research/catch-delta-screen-plan.ko.md"
agent = delta.agent
need = agent.check
SKU = bridge.SKU
LANES = ("full", "adaptive", "last")
TARGET = ("offline", "final", "evicted", "torn", "scheduled", "late")
BLOCK = ("expired", "removed", "resumed", "cancel", "inflight", "fee")
CASES = TARGET + BLOCK


def series(name, t):
    need(name in CASES)

    def board(at, first):
        return {
            "version": 1,
            "store": "shop1",
            "channel": "mobile",
            "at": at,
            "currency": "KRW",
            "offers": first
            + [
                {
                    "sku": f"SKU{i:04}",
                    "price": (85000 + i + (at >= t and i == 99)),
                    "active": True,
                    "start": t - 600,
                    "end": t + 600,
                    "episode": f"D{i:04}",
                }
                for i in range(1, 100)
            ],
        }

    old = {
        "sku": SKU,
        "price": 95000,
        "active": True,
        "start": t - 600,
        "end": t + 8,
        "episode": "A",
    }
    current = dict(old, episode="B")
    if name == "late":
        current["end"] = t + 3
    elif name == "scheduled":
        current["start"] = t
    elif name == "expired":
        current.update(end=t - 1, active=False)
    elif name == "resumed":
        current = old
    middle = old if name in ("final", "inflight", "cancel", "fee") else current
    if name in ("resumed", "scheduled"):
        middle = dict(middle, active=False)
    if name == "expired":
        middle = dict(middle, active=True)
    return [
        board(t - 300, [old]),
        board(t - 20, [middle]),
        board(t, [] if name == "removed" else [current]),
        board(t + 1, []),
    ]


def setup(root, name, t):
    first, middle, current, _ = series(name, t)
    source = root / "store"
    keep = 2 if name == "evicted" else 32
    token = delta.publish(source, first, keep)
    initial = delta.answer(source)
    for lane in LANES:
        path = root / lane
        need(delta.initialize(path, initial) == token)
        need(
            delta.device(
                path,
                "arm",
                {"sku": SKU, "limit": 100000, "now": first["at"] * 1000 + 10},
            )
            == {"status": "watching"}
        )
    delta.publish(source, middle, keep)
    delta.publish(source, current, keep)


def last_only(first, middle, current):
    """A deliberately incomplete last step ignoring earlier changed SKUs."""
    lost = delta.rows(first)
    final = delta.diff(middle, current)
    for key in final["remove"]:
        lost.pop(key, None)
    lost.update({r["sku"]: r for r in final["upsert"]})
    return delta.packed(dict(current, offers=list(lost.values())))


def trial(root, name, t, lane, panels=None, history=None):
    first, middle, current, deleted = series(name, t)
    path = root / lane
    source = root / "store"
    log = {"kinds": [], "time": []}

    def now():
        value = screen.now() if history is None else history["time"][len(log["time"])]
        need(t * 1000 + 100 <= value <= (t + 2) * 1000)
        if log["time"]:
            need(value >= log["time"][-1])
        log["time"].append(value)
        return value

    def receive(packet):
        msg = agent.read(agent.encode(packet))
        log["kinds"].append(msg["kind"])
        return delta.install(path, msg)

    def inspect():
        out = delta.device(path, "inspect", {"now": now()})
        need(out["status"] == "checked")
        return out["requests"]

    now()
    if lane == "last":
        reply = last_only(first, middle, current)
    else:
        reply = delta.answer(source, delta.cursor(path) if lane == "adaptive" else None)
    if lane == "adaptive" and name == "torn":
        need(reply["kind"] == "delta" and len(reply["upsert"]) == 2)
        try:
            receive(dict(reply, upsert=reply["upsert"][1:]))
        except ValueError:
            need(delta.cursor(path) is None)
            try:
                inspect()
            except ValueError:
                log["held"] = True
            else:
                raise AssertionError("Corrupt result used")
        else:
            raise AssertionError("Partial patch accepted")
        reply = delta.answer(source, delta.cursor(path))
    token = receive(reply)
    actual = delta.local(path)
    need(token == delta.stamp(actual))
    log["complete"] = actual == current
    if lane != "last":
        need(log["complete"])
    requests = inspect()
    log["calls"] = len(requests)
    need(len(requests) <= 1)
    log["result"] = "quiet"
    if requests:
        event = requests[0]
        need(event["status"] == "check" and event["sku"] == SKU)
        quote = bridge.quote(name, current, now())
        log["quote"] = quote
        if name == "cancel":
            need(delta.device(path, "cancel", {"sku": SKU}) == {"status": "withdrawn"})
            log["cancel"] = now()
        if name == "inflight":
            if history is None:
                bridge.wait((t + 1) * 1000 + 50)
            need(now() >= (t + 1) * 1000)
            delta.publish(source, deleted)
            after = delta.answer(
                source, delta.cursor(path) if lane == "adaptive" else None
            )
            receive(after)
            need(delta.local(path) == deleted)
        data = {"sku": SKU, "ticket": event["ticket"], "now": now(), "quote": quote}
        receipt = delta.device(path, "confirm", data)
        log["result"] = receipt["status"]
        if receipt["status"] == "local_card":
            need(receipt["sku"] == SKU and receipt["total"] == 99000)
            log["card"] = receipt
            if panels is not None:
                panels.send(lane, receipt)
        data["now"] = now()
        retry = delta.device(path, "confirm", data)
        need(retry == {"status": "spent"})
        log["retry"] = retry["status"]
    log["recheck"] = len(inspect())
    need(log["recheck"] == int(name == "fee"))
    need(history is None or log == history)
    return log


def source_stamp():
    # Replay the current delta implementation, even after unrelated changes.
    return {
        str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in [
            PLAN,
            Path(__file__).resolve(),
            *(
                Path(m.__file__).resolve()
                for m in (screen, screen.native, screen.finish, bridge, agent)
            ),
        ]
    }


def measure(cases=CASES):
    doc = {"sources": source_stamp(), "waves": []}
    with (
        tempfile.TemporaryDirectory() as tmp,
        screen.Screens(LANES, sku=SKU) as panels,
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        doc["templates"] = panels.templates
        for name in cases:
            root = Path(tmp) / name
            root.mkdir()
            t = (screen.now() + 1500) // 1000
            setup(root, name, t)
            panels.start()
            bridge.wait(t * 1000 + 100)
            jobs = {
                lane: pool.submit(trial, root, name, t, lane, panels) for lane in LANES
            }
            logs = {lane: job.result() for lane, job in jobs.items()}
            bridge.wait(t * 1000 + 5120)
            capture = panels.finish()
            print(
                name,
                [row["result"] for row in logs.values()],
                [f["ms"] for f in capture.values()],
                flush=True,
            )
            doc["waves"].append(
                {
                    "t": t,
                    "name": name,
                    "logs": logs,
                    "frames": base64.b64encode(
                        zlib.compress(agent.encode(capture))
                    ).decode(),
                }
            )
    need(source_stamp() == doc["sources"])
    return doc


def verify(doc, cases=CASES):
    need(
        doc["sources"] == source_stamp()
        and sorted(doc["templates"].values()) == ["blank", "exact", "wrong"]
    )
    need([w["name"] for w in doc["waves"]] == list(cases))
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for wave in doc["waves"]:
            t, name = wave["t"], wave["name"]
            root = Path(tmp) / name
            root.mkdir()
            frames = agent.read(
                zlib.decompress(base64.b64decode(wave["frames"], validate=True))
            )
            need(frames.keys() == wave["logs"].keys() == set(LANES))
            results[name] = {}
            # Isolate the final concurrent removal in each offline replay.
            for lane in LANES:
                location = root / lane
                location.mkdir()
                setup(location, name, t)
                log = trial(location, name, t, lane, history=wave["logs"][lane])
                if lane == "adaptive":
                    kinds = {
                        "evicted": ["full"],
                        "torn": ["delta", "full"],
                        "inflight": ["delta", "delta"],
                    }
                    need(log["kinds"] == kinds.get(name, ["delta"]))
                else:
                    need(
                        log["kinds"]
                        == ["full"] * (1 + (name == "inflight" and log["calls"] > 0))
                    )
                frame = frames[lane]
                stop = (t + 3 if name == "late" else t + 8) * 1000
                grade = screen.grade(frame, t * 1000, stop)
                need(grade["covered"] and not grade["wrong"])
                if log["result"] == "local_card":
                    card = log["card"]
                    need(len(frame["sends"]) == 1)
                    sent = frame["sends"][0][0]
                    need(card["issued_ms"] <= sent < card["start_before_ms"])
                else:
                    need(not frame["sends"])
                results[name][lane] = dict(
                    grade,
                    hit=name in TARGET and grade["timely"],
                    incorrect=grade["shown"] and name in BLOCK,
                    result=log["result"],
                    complete=log["complete"],
                )
    return results


def summary(results):
    for lane in LANES:
        rows = [case[lane] for case in results.values()]
        print(
            lane,
            {
                f: sum(r[f] for r in rows)
                for f in ["hit", "incorrect", "sends", "unknown", "wrong", "runs"]
            },
            "max gap",
            max(r["gap_ms"] for r in rows),
            "min/max visible",
            [r["ms"] for r in rows if r["shown"]],
        )


def main():
    need(sys.argv[1:] in ([], ["--smoke"], ["--replay"], ["--measure"]))
    if sys.argv[1:]:
        smoke = sys.argv[1:] == ["--smoke"]
        cases = ("offline", "inflight") if smoke else CASES
        doc = measure(cases)
        result = verify(doc, cases)
        if sys.argv[1:] == ["--measure"]:
            need(FILE.resolve() == FILE)
            with FILE.open("x") as f:
                f.write(json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n")
    else:
        result = verify(json.loads(FILE.read_bytes()))
    summary(result)


if __name__ == "__main__":
    main()
