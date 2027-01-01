"""Exercise read-only OpenClaw MCP in a disposable, network-isolated due-time trial."""

import argparse
import json
import subprocess
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-duewatch-host.json"
APPS = {
    "agent.py": ROOT / "tools/offerwatch_renew_rechecktime_agent.py",
    "review.py": ROOT / "tools/offerwatch_renew_rechecktime.py",
    "wait.py": ROOT / "tools/offerwatch_renew_duewatch.py",
    "openclaw.cjs": ROOT / "tools/offerwatch_renew_duewatch_openclaw.cjs",
}
PIN = "cdc2b476ce0569bcaf90d22915605dc6804b6571445efa6b17610ba72c5635b3"
EXPECTED = {
    **{k: lab.EXPECTED[k] for k in ("openclaw", "node", "python", "interfaces")},
    "entry": lab.EXPECTED["runtime_entry"],
    "sessions": 3,
    "tools": 0,
    "sent": 0,
    "model_calls": 0,
}
TIMES = {"OW-A": 350, "OW-D": 1650, "OW-C": 2350, "OW-E": 3150, "OW-F": 3150}
need = lab.need
exact = lab.exact


def sources():
    paths = [
        WORKER,
        Path(lab.__file__),
        ROOT / "optional/skill_openclaw.py",
        *APPS.values(),
    ]
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    lab.need(raw.count(marker) == 1)
    return {
        "script": lab.digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        **{str(p.relative_to(ROOT)): lab.digest(p.read_bytes()) for p in paths},
    }


def sandbox():
    with patch.object(lab, "WORKER", WORKER):
        cmd = lab.sandbox(APPS["agent.py"])
    cmd[cmd.index("/lab/finish.pyz")] = "/lab/agent.py"
    i = cmd.index("--remount-ro")
    for name, path in APPS.items():
        if name != "agent.py":
            need(path.resolve(strict=True) == path)
            cmd[i:i] = ["--ro-bind", path, "/lab/" + name]
    return cmd


def stamps(*times):
    need(all(type(t) is int for t in times))
    need(all(a <= b for a, b in pairwise(times)))


def check_listener(run, duration, raw, sent):
    """Check each fresh MCP response separately from the host callback."""
    need(set(run) == {"started", "elapsed", "ms", "calls", "deliveries", "stats"})
    exact(run["ms"], duration)
    begin = run["started"]
    last = begin + run["elapsed"]
    stamps(duration - 5, run["elapsed"], duration + 2500)
    calls = run["calls"]
    deliveries = run["deliveries"]
    stats = run["stats"]
    counts = stats["waiter"]
    need(
        set(counts)
        == {
            "scans",
            "reads",
            "timer",
            "changes",
            "guard",
            "wakes",
            "groups",
            "items",
            "holds",
        }
    )
    need(all(type(v) is int and v >= 0 for v in counts.values()))
    need(
        counts["guard"] == 0
        and counts["scans"] == 1 + counts["timer"] + counts["changes"]
    )
    need(counts["scans"] <= counts["reads"] <= counts["scans"] * 2)
    exact(
        stats,
        {
            "reads": len(raw),
            "signals": len(raw),
            "holds": sent.count(None),
            "items": sum(len(items or "") for items in sent),
            "waiter": counts,
        },
    )
    need(
        counts["groups"] + counts["holds"] == len(raw)
        and counts["holds"] == sent.count(None)
    )
    for (t, u, state, items), (v, result, shown), want, out in zip(
        calls, deliveries, raw, sent, strict=True
    ):
        stamps(begin, t, u, v, last)
        exact(
            [state, items],
            ["hold" if want is None else "ready", ["OW-" + k for k in want or ""]],
        )
        exact(
            [result, shown],
            ["hold" if out is None else "ready", ["OW-" + k for k in out or ""]],
        )
        need(set(shown) <= set(items))
        begin = v


def compare(trial):
    need(set(trial) == {"edits", "signal", "fast", "even", "odd"})
    targets = [
        ("initial", -250, -50),
        ("unchanged", 630, 820),
        ("revoke", 875, 1029),
        ("later", 1030, 1169),
        ("earlier", 1170, 1350),
    ]
    for (action, t, u), (name, lo, hi) in zip(trial["edits"], targets, strict=True):
        need(action == name)
        stamps(lo, t, u, hi)
    run = trial["signal"]
    expected = ["A", "D", "C", "EF"]
    check_listener(run, 4400, expected, expected)
    counts = run["stats"]["waiter"]
    need(counts["changes"] >= 4 and counts["timer"] >= 4 and counts["items"] == 5)
    need(run["started"] < 0 and run["started"] + run["elapsed"] >= 4000)
    for (t, _, _, _), (done, _, items) in zip(
        run["calls"], run["deliveries"], strict=True
    ):
        for k in items:
            stamps(TIMES[k], t, done, TIMES[k] + 499)
    need(run["deliveries"][0][0] < trial["edits"][1][1])
    for key, phase, step in [("fast", 0, 100), ("even", 0, 1000), ("odd", 500, 1000)]:
        last = 0
        for target, (t, u, state, items) in zip(
            range(phase, 4000, step), trial[key], strict=True
        ):
            stamps(last, t, u, 4100)
            stamps(target, t, target + 99)
            need(state == "ready" and items == sorted(set(items)))
            must = {k for k, start in TIMES.items() if t >= start and u < start + 500}
            may = {k for k, start in TIMES.items() if u >= start and t < start + 500}
            need(must <= set(items) <= may)
            last = u


def summarize(trial):
    result = {}
    for key in ("signal", "fast", "even", "odd"):
        outcomes = (
            trial[key]["deliveries"]
            if key == "signal"
            else [row[1:] for row in trial[key]]
        )
        latency = {}
        returned = 0
        for end, _, items in outcomes:
            for sku in items:
                if TIMES[sku] <= end < TIMES[sku] + 500:
                    latency.setdefault(sku, end - TIMES[sku])
                returned += 1
        result[key] = {"reads": len(outcomes), "returned": returned, "latency": latency}
    return result


def verify(doc):
    need(set(doc) == {"sources", "host", "summary"})
    exact(doc["sources"], sources())
    data = doc["host"]
    need(
        set(data)
        == set(EXPECTED) | {"comparison", "race", "idle", "restart", "hold", "closed"}
    )
    exact({k: data[k] for k in EXPECTED}, EXPECTED)
    compare(data["comparison"])
    exact(doc["summary"], summarize(data["comparison"]))
    check_listener(data["race"], 750, ["ST", "ST"], ["S", "T"])
    check_listener(data["restart"], 650, ["ST"], ["ST"])
    check_listener(data["idle"], 1150, ["U"], ["U"])
    idle = data["idle"]
    counts = idle["stats"]["waiter"]
    need(counts["changes"] == 0 and counts["timer"] >= 1)
    stamps(
        idle["started"], 100, 550, idle["calls"][0][0], idle["deliveries"][0][0], 1149
    )
    check_listener(data["hold"], 750, [None, "V"], [None, "V"])
    check_listener(data["closed"], 500, [], [])
    return doc


def measure():
    before = sources()
    raw = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=60
    )
    data = json.loads(raw, object_pairs_hook=lab.unique)
    return verify(
        {"sources": before, "host": data, "summary": summarize(data["comparison"])}
    )


def read():
    raw = OUT.read_bytes()
    doc = json.loads(raw, object_pairs_hook=lab.unique)
    lab.need(lab.digest(raw) == PIN and lab.canonical(doc) == raw)
    return verify(doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--capture", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.capture:
        if OUT.exists():
            raise FileExistsError(OUT)
        doc = measure()
        with OUT.open("xb") as f:
            f.write(lab.canonical(doc))
    else:
        doc = read()
        if args.replay:
            print("Replay", measure()["summary"])
    print(lab.digest(OUT.read_bytes()), doc["summary"])


if __name__ == "__main__":
    main()
