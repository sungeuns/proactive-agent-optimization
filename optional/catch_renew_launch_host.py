"""Compare three wake-up paths on a disposable OpenClaw session. Offline by default."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab
from . import catch_renew_compact_kit as kit

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
HELPER = WORKER.with_name("catch_renew_launch_host_watch.cjs")
PLAN = ROOT / "research/catch-renew-launch-host-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-launch-host.json"
PIN = "6eadc650d9480f93a9b8d7b7adff1d7d66f12db1ad1899187d29a736b3c183bd"
MODES = ("poll", "subscription", "watch")
METHODS = [
    "acquireLease",
    "callTool",
    "canReadLocalFiles",
    "dispose",
    "getCatalog",
    "getPrompt",
    "getServerRequestTimeoutMs",
    "isRequesterScopedServer",
    "joinCleanup",
    "listPrompts",
    "listResourceTemplates",
    "listResources",
    "listTools",
    "markUsed",
    "peekCatalog",
    "readResource",
]
ACTIVE = ("candidate", "submitted", "unconfirmed")
BAD = ("extra", "public", "future", "expired", "tooLong", "unknown")
TRIALS = 3
need, exact = lab.need, lab.exact


def sources():
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "script": lab.digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "archive": lab.digest(kit.bundle()),
        **{
            str(p.relative_to(ROOT)): lab.digest(p.read_bytes())
            for p in (
                PLAN,
                WORKER,
                HELPER,
                Path(lab.__file__),
                ROOT / "optional/skill_openclaw.py",
            )
        },
    }


def sandbox(app):
    with patch.object(lab, "WORKER", WORKER):
        cmd = lab.sandbox(app)
    cmd[cmd.index("/lab/finish.pyz")] = "/lab/" + kit.OUT.name
    i = cmd.index("--remount-ro")
    need(HELPER.resolve(strict=True) == HELPER)
    cmd[i:i] = ["--ro-bind", HELPER, "/lab/watch.cjs"]
    return cmd


def ordered(*times):
    need(all(type(t) is int and t >= 0 for t in times))
    need(list(times) == sorted(times))


def check_stream(trace):
    need(
        set(trace)
        == {"emitted", "seen", "stats", "pollStart", "pollStop", "demoStart", "expiry"}
    )
    emitted, seen = trace["emitted"], trace["seen"]
    need(len(emitted) == 81 and set(seen) == set(trace["stats"]) == set(MODES))
    ordered(
        trace["pollStart"],
        trace["demoStart"],
        emitted[0][0],
        emitted[0][1],
        trace["expiry"],
        emitted[1][0],
        emitted[-1][0] + 1000,
        trace["pollStop"],
    )
    prev = 0
    for idx, (start, end, kind) in enumerate(emitted):
        ordered(prev + 1, start, end)
        expected = 0 if idx == 0 else (idx - 1 if idx <= 16 else idx - 17) % 3
        need(kind == ACTIVE[expected] and 1999 <= end - start <= 2000)
        prev = start
    for mode, rows in seen.items():
        previous = delivery = 0
        for start, end, kind, at in rows:
            ordered(previous + 1, start, at, end - 1)
            ordered(delivery, at, trace["pollStop"])
            need([start, end, kind] in emitted)
            previous, delivery = start, at
        stats = trace["stats"][mode]
        need(set(stats) == {"quiet", "repeats", "reads", "failures"})
        need(all(type(t) is int and t >= 0 for t in stats.values()))
        need(stats["failures"] == 0 and stats["quiet"] >= 1)
        need(stats["reads"] == len(rows) + stats["repeats"] + stats["quiet"])
        need(rows and rows[0][:3] == emitted[0])
    need(trace["stats"]["watch"]["repeats"] >= 1)


def check_host(host, archive):
    expected = {
        **{k: lab.EXPECTED[k] for k in ("openclaw", "interfaces", "node", "python")},
        "entry": lab.EXPECTED["runtime_entry"],
        "archive": archive,
        "raw": [],
        "servers": ["offerwatch-bulletin"],
        "methods": METHODS,
        "tools": 0,
        "sent": 0,
        "model_calls": 0,
        "probes": dict.fromkeys(BAD, "quiet"),
    }
    exact(
        {k: v for k, v in host.items() if k not in ("test", "restart", "startup")},
        expected,
    )
    ordered(host["startup"])
    check_stream(host["test"])
    trial = host["restart"]
    need(set(trial) == {"issued", "received", "start", "at", "startup", "done"})
    exact(trial["received"], [trial["issued"]])
    start, end, kind = trial["issued"]
    ordered(
        host["test"]["pollStop"],
        start,
        trial["start"],
        trial["at"],
        trial["done"],
        end + 10000,
    )
    ordered(trial["startup"])
    need(trial["at"] < end and kind == "submitted" and end - start == 15000)


def summarize(hosts):
    result = {
        "runs": len(hosts),
        "signals": 80 * len(hosts),
        "initial_ms": [h["startup"] for h in hosts],
        "restart_ms": [h["restart"]["at"] - h["restart"]["start"] for h in hosts],
        "restart_repeats": sum(len(h["restart"]["received"]) for h in hosts),
    }
    for mode in MODES:
        streams = [h["test"] for h in hosts]
        rows = [t["seen"][mode][1:] for t in streams]
        lags = sorted(row[-1] - row[0] for run in rows for row in run)
        slow = sum(
            row[:3] in test["emitted"][1:17]
            for test, run in zip(streams, rows, strict=True)
            for row in run
        )
        result[mode] = {
            "by_run": [len(run) for run in rows],
            "seen": len(lags),
            "250ms": slow,
            "50ms": len(lags) - slow,
            "reads_including_demo": sum(t["stats"][mode]["reads"] for t in streams),
            "p95_ms": lags[(95 * len(lags) - 1) // 100] if lags else None,
        }
    return result


def verify(doc):
    need(set(doc) == {"sources", "hosts", "summary"})
    exact(doc["sources"], sources())
    need(len(doc["hosts"]) == TRIALS)
    for host in doc["hosts"]:
        check_host(host, doc["sources"]["archive"])
    exact(doc["summary"], summarize(doc["hosts"]))
    return doc


def measure():
    before = sources()
    hosts = []
    with tempfile.TemporaryDirectory(
        dir=ROOT if (ROOT / "artifacts").is_dir() else None
    ) as directory:
        app = Path(directory).resolve() / kit.OUT.name
        app.write_bytes(kit.bundle())
        cmd = sandbox(app)
        for _ in range(TRIALS):
            raw = subprocess.check_output(
                cmd, env={}, stdin=subprocess.DEVNULL, timeout=60
            )
            data = json.loads(raw, object_pairs_hook=lab.unique)
            check_host(data, before["archive"])
            hosts.append(data)
    return verify({"sources": before, "hosts": hosts, "summary": summarize(hosts)})


def read():
    raw = OUT.read_bytes()
    doc = json.loads(raw, object_pairs_hook=lab.unique)
    need(lab.digest(raw) == PIN and lab.canonical(doc) == raw)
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
        with OUT.open("xb") as target:
            target.write(lab.canonical(doc))
    else:
        doc = read()
        if args.replay:
            print("Replay", measure()["summary"])
    print(lab.digest(OUT.read_bytes()), doc["summary"])


if __name__ == "__main__":
    main()
