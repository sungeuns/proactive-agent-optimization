"""Exercise read-only OpenClaw MCP in a disposable, network-isolated shared verification trial."""

import argparse
import json
import subprocess
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-onecheck-host.json"
APPS = {
    "agent.py": ROOT / "tools/offerwatch_renew_rechecktime_agent.py",
    "review.py": ROOT / "tools/offerwatch_renew_rechecktime.py",
    "wait.py": ROOT / "tools/offerwatch_renew_duewatch.py",
    "share.py": ROOT / "tools/offerwatch_renew_onecheck.py",
    "lease.py": ROOT / "tools/offerwatch_renew_duewatch_lease.py",
    "shared.cjs": ROOT / "tools/offerwatch_renew_onecheck_openclaw.cjs",
    "openclaw.cjs": ROOT / "tools/offerwatch_renew_duewatch_openclaw.cjs",
}
PIN = "eca6ddddb4afd421efaad9d8f5abd9c6f6f1c0528d6e1b87f1ce9dc7346b877f"
EXPECTED = {
    **{k: lab.EXPECTED[k] for k in ("openclaw", "node", "python", "interfaces")},
    "entry": lab.EXPECTED["runtime_entry"],
    "sessions": 5,
    "tools": 0,
    "sent": 0,
    "model_calls": 0,
}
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


def inspect_calls(reads, lower=0):
    for start, end in reads:
        stamps(lower, start, end)
        lower = end
    return lower


def check_path(phase, state, verdict=None, start=0):
    """One automatic dispatch, then a fresh resource read for every local claim."""
    need(set(phase) == {"stats", "reads", "results", "checks"})
    reads = phase["reads"]
    exact(phase["stats"], {"signals": 1, "reads": 1, "holds": 0, "items": 1})
    (result,) = phase["results"]
    finish, outcome, claims, waits, checks = result
    need(outcome == state and type(claims) is type(waits) is int)
    need(0 <= waits < claims and claims == waits + 1 and len(reads) == claims + 1)
    exact(checks, int(verdict is not None))
    need(len(phase["checks"]) == checks)
    done = inspect_calls(reads, start)
    stamps(done, finish)
    if verdict:
        (event,) = phase["checks"]
        begin, end, until, observed = event
        need(observed == verdict)
        stamps(done, begin, end, finish, until)
        need(0 < until - begin <= 1600)
        if verdict != "retry":
            need(end - begin >= 245)


def comparison(data):
    controls = data["independent"]
    runs = data["shared"]
    need(len(controls) == len(runs) == 3)
    for control in controls:
        need(set(control) == {"reads", "checks", "stats"})
        exact(control["stats"], {"signals": 1, "reads": 1, "holds": 0, "items": 1})
        need(len(control["reads"]) == 1)
        (check,) = control["checks"]
        begin, end, verdict = check
        stamps(inspect_calls(control["reads"], 700), begin, end)
        need(verdict == "accept" and end - begin >= 245)
    winners = []
    for run in runs:
        state = run["results"][0][1]
        need(state in ("won", "done"))
        check_path(run, state, "accept" if state == "won" else None, 700)
        if state == "won":
            winners.append(run)
    (winner,) = winners
    # The watchers overlapped, rather than the other sessions arriving after resolution.
    need(max(r["reads"][1][1] for r in runs) <= winner["checks"][0][1])
    need(sum(r["results"][0][3] for r in runs) >= 1)


def summarize(data):
    runs = data["shared"]
    (winner,) = [r for r in runs if r["results"][0][1] == "won"]
    return {
        "control_checks": sum(len(r["checks"]) for r in data["independent"]),
        "shared_checks": sum(len(r["checks"]) for r in runs),
        "control_reads": sum(len(r["reads"]) for r in data["independent"]),
        "shared_reads": sum(len(r["reads"]) for r in runs),
        "waiting": sum(bool(r["results"][0][3]) for r in runs),
        "control_first_ms": min(r["checks"][0][1] for r in data["independent"]) - 700,
        "winner_ms": winner["results"][0][0] - 700,
        "takeover_after_expiry_ms": data["takeover"]["checks"][0][0]
        - data["crash"]["until"],
    }


def verify(doc):
    need(set(doc) == {"sources", "host", "summary"})
    exact(doc["sources"], sources())
    data = doc["host"]
    scenarios = {
        "restart": ("done", None),
        "sameEvent": ("done", None),
        "nextEvent": ("won", "accept"),
        "revoked": ("stale", "accept"),
        "rejected": ("rejected", "reject"),
        "repeatReject": ("done", None),
        "retry": ("retry", "retry"),
        "afterRetry": ("won", "accept"),
    }
    need(
        set(data)
        == set(EXPECTED)
        | set(scenarios)
        | {"independent", "shared", "crash", "takeover", "afterRevoke"}
    )
    exact({k: data[k] for k in EXPECTED}, EXPECTED)
    comparison(data)
    for key, (state, verdict) in scenarios.items():
        check_path(data[key], state, verdict)
    exact(
        data["afterRevoke"],
        {
            "reads": [],
            "results": [],
            "checks": [],
            "stats": {"signals": 0, "reads": 0, "holds": 0, "items": 0},
        },
    )
    crash = data["crash"]
    need(set(crash) == {"reads", "begin", "stopped", "until", "code"})
    exact(crash["code"], 73)
    need(len(crash["reads"]) == 2)
    stamps(
        inspect_calls(crash["reads"]),
        crash["begin"],
        crash["stopped"],
        crash["until"] - 1,
    )
    handoff = data["takeover"]
    check_path(handoff, "won", "accept", crash["stopped"])
    need(handoff["results"][0][3] >= 1)
    stamps(handoff["reads"][1][1], crash["until"], handoff["checks"][0][0])
    exact(doc["summary"], summarize(data))
    return doc


def measure():
    before = sources()
    raw = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=60
    )
    data = json.loads(raw, object_pairs_hook=lab.unique)
    return verify({"sources": before, "host": data, "summary": summarize(data)})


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
