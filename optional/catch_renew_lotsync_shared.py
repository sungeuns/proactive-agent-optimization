"""Measure MCP reads and local decisions with the same product, time and recipients."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter_ns

from tools import offerwatch_renew_lotsync as sync
from tools import offerwatch_renew_lotsync_client as client
from tools import offerwatch_renew_lotsync_group as group_tool

from . import catch_renew_lotsync_kit as kit
from .catch_renew_lotsync import capture, exact, load, need, old

OUT = kit.ROOT / "results/measured/catch-renew-lotsync-shared.json"
POLICIES = {"each": 128, "pair": 4, "shared": 1}
MODES = ("first", "repeat")


def listeners():
    return [
        sync.Watch("shop", capture.SKUS, a, b, 4000, (a + b) * 96000 + 4000 + delta)
        for delta in range(32)
        for a, b in capture.lab.BOTH
    ]


def step(group, frames, at):
    decisions = []
    for i, watch in enumerate(group):
        frame = frames[i % len(frames)] if frames else None
        result = watch.step(at, frame)
        decisions.append(
            [result[k] for k in ("action", "visible", "gap", "verdict", "total")]
        )
    return decisions


def trial(mode, rows, app, path):
    batches = {k: listeners() for k in POLICIES}
    results = []
    client.replace(path, rows[0]["store"]["sync"]["frame"])
    with client.server(app, path, False) as conn:
        for index, row in enumerate(rows):
            obs = row["store"]["sync"]
            read = obs["push"] or obs["repair"]
            frame = obs["frame"]
            at = frame["observed"]
            client.replace(path, frame)
            order = list(POLICIES)
            if mode == "repeat":
                order.reverse()
            cut = index % len(order)
            metrics = {}
            reference = None
            for key in order[cut:] + order[:cut]:
                n = POLICIES[key] if read else 0
                old_count, old_bytes = conn.count, conn.traffic
                t = perf_counter_ns()
                frames = [conn.read() for _ in range(n)]
                calls = perf_counter_ns()
                decisions = step(batches[key], frames, at)
                end = perf_counter_ns()
                need(all(f == frame for f in frames))
                if reference is not None:
                    exact(reference, decisions)
                reference = decisions
                metrics[key] = [
                    conn.count - old_count,
                    conn.traffic - old_bytes,
                    calls - t,
                    end - t,
                ]
            results.append([metrics, old.lab.digest(client.encode(reference))])
        need(conn.notices == 0)
    return results


def experiment():
    app = kit.app()
    results = {"app": old.lab.digest(app)}
    with tempfile.TemporaryDirectory(dir=kit.ROOT / "artifacts") as d:
        path = Path(d).resolve() / "LotSync.pyz"
        path.write_bytes(app)
        for mode in MODES:
            results[mode] = trial(
                mode, load(mode)["rows"], path, path.with_name("board.json")
            )
            print(mode, len(results[mode]), flush=True)
    return results


def inspect(data):
    need(set(data) == {"app", *MODES})
    exact(data["app"], old.lab.digest(kit.app()))
    amounts = {k: Counter() for k in POLICIES}
    actions = Counter()
    for mode in MODES:
        group = listeners()
        public = group_tool.Group(kit.profiles())
        n = 0
        for raw, (metrics, digest) in zip(load(mode)["rows"], data[mode], strict=True):
            obs = raw["store"]["sync"]
            read = obs["push"] or obs["repair"]
            frame = obs["frame"]
            decisions = step(group, [frame] if read else [], frame["observed"])
            exact(old.lab.digest(client.encode(decisions)), digest)
            exact(decisions[2][0], obs["out"][1]["action"])
            candidate = public.apply(frame["observed"], frame if read else None)
            exact(candidate["visible"], sum(d[1] for d in decisions))
            exact(
                candidate["actions"],
                {
                    k: [d[0], d[4]]
                    for k, d in zip(public.watches, decisions, strict=True)
                    if d[0] != "hold"
                },
            )
            actions.update(d[0] for d in decisions)
            n += read
            need(set(metrics) == set(POLICIES))
            for key, (count, traffic, reading, elapsed) in metrics.items():
                exact(count, POLICIES[key] if read else 0)
                need(all(type(x) is int for x in (traffic, reading, elapsed)))
                need(0 <= reading <= elapsed and elapsed > 0)
                need(
                    (count == traffic == 0)
                    or count > 0
                    and count * 200 < traffic < count * 1400
                )
                amounts[key].update(
                    reads=count, bytes=traffic, readNs=reading, totalNs=elapsed
                )
        exact(n, 139)
    return {**{k: dict(c) for k, c in amounts.items()}, "actions": dict(actions)}


PINS = {
    "": "8dabe3132294ebf8cce57daf7fc715018a5bdb489563f87162d35ed01a7d2ea1",
    "-b": "fd54d3a0ec77b90c91b7036dc421a79f0c6d4679d610a3a0d75542cbad44fa1e",
    "-c": "95e78232154e902463d4fc3edd9415b699ea8945a4509d3c3a2dcba2d908440b",
}


def replay():
    for suffix, expected in PINS.items():
        raw = OUT.with_name(OUT.stem + suffix + ".json").read_bytes()
        exact(old.lab.digest(raw), expected)
        data = json.loads(raw)
        need(raw == old.lab.canonical(data))
        yield inspect(data)


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        results = experiment()
        print(inspect(results))
        print(old.lab.digest(old.lab.canonical(results)))
    else:
        for counts in replay():
            print(counts)
