"""Verify the recorded public MCP handoff. No SDK is needed for this check."""

import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-firstecho-mcp.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "0a185f408065c3ea68377b6d092ac0391f2456d3744a05b5e36fd9e05d139e93"
FILES = (
    "research/catch-renew-firstecho-mcp-plan.ko.md",
    "tests/renew-firstecho-mcp.cjs",
    "tools/offerwatch_renew_firstecho_mcp.cjs",
    "tools/offerwatch_renew_firstwindow_mcp.py",
    "tools/offerwatch_renew_firstwindow.py",
    "tools/offerwatch_renew_firstwindow_signal.py",
    "tools/offerwatch_renew_firstagain.py",
    "tools/offerwatch_renew_firstagain_cart.py",
    "tools/offerwatch_catch_origin_mcp.py",
    "tools/offerwatch_catch_bridge.py",
)
VERSIONS = ["2025-11-25", "2026-07-28"]
NAMES = ["events", "periodic", "retry", "reconnect", "slow"]


def need(test):
    if not test:
        raise ValueError("Unexpected public MCP observation")


def load():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def audit(row):
    name = row["name"]
    stats = row["stats"]
    need(all(type(n) is int and n >= 0 for n in stats.values()))
    reads = row["serverReads"]
    need(reads == stats["reads"] and row["maxActive"] == 1)
    calls = row["calls"]
    need(len(calls) == stats["delivered"] > 0)
    need(reads == len(calls) + stats["duplicates"] + stats["errors"])
    need(calls[0]["reason"] == "start")
    seq = [r["seq"] for r in calls]
    times = [r["ms"] for r in calls]
    need(times == sorted(times) and times[0] >= 0)
    need(seq == sorted(seq))
    need(row["events"] == len(row["lost"]) + stats["notices"])
    need(stats["accepted"] + stats["retries"] + int(name == "slow") == len(calls))
    need(stats["subscriptions"] == (3 if name == "reconnect" else 1))
    if name != "reconnect":
        need(stats["errors"] == 0)
    if name != "retry":
        need(stats["retries"] == 0)
    if name in ("periodic", "events"):
        need(row["events"] == 3 and row["lost"] == [1, 3])
        need(row["observedUntilMs"] - row["publishedMs"] >= 1400)
        need(times[1] <= row["publishedMs"])
        need(calls[1]["reason"] == "update")
        if name == "periodic":
            need(seq == [1, 3, 4] and row["periodMs"] == 700)
            need(stats["ticks"] >= 2 and stats["duplicates"] >= 1)
            need(calls[2]["reason"] == "periodic")
            need(row["delayMs"] == times[2] - row["publishedMs"] >= 0)
            need(times[2] <= row["observedUntilMs"])
        else:
            need(seq == [1, 3] and row["periodMs"] == 0)
            need(reads == 2 and row["delayMs"] is None and stats["ticks"] == 0)
    else:
        need(not row["lost"])
        if name == "retry":
            need(
                seq == [5, 5, 5] and stats["retries"] == 2 and stats["duplicates"] >= 1
            )
            need(row["statuses"] == [200, 304, 304] and row["events"] == 0)
            need(all(c["reason"] == "periodic" for c in calls[1:]))
        elif name == "reconnect":
            need(seq == [9, 11] and stats["errors"] >= 4)
            need(calls[1]["reason"] == "reconnect")
        elif name == "slow":
            need(seq == [14, 15, 16, 17] and row["interrupted"] is True)
            need(
                stats["coalesced"] >= 32
                and stats["ticks"] >= 2
                and stats["accepted"] == 3
            )
        else:
            raise ValueError(name)
    return {
        "seq": seq,
        "reads": reads,
        "duplicates": stats["duplicates"],
        "bytes": stats["bytes"],
        "accepted": stats["accepted"],
        "errors": stats["errors"],
        "lastRecoveryMs": row.get("delayMs"),
    }


def summarize(data):
    need(data["sdk"] == "2.6.0" and data["period"] == 700)
    need([case["version"] for case in data["cases"]] == VERSIONS)
    report = {}
    for case in data["cases"]:
        trials = case["trials"]
        need([r["name"] for r in trials] == NAMES)
        report[case["version"]] = {r["name"]: audit(r) for r in trials}
    return {
        "input": PIN,
        "sources": {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES},
        "sdk": data["sdk"],
        "periodMs": data["period"],
        "trials": report,
    }


def check():
    out = summarize(load())
    need(out == json.loads(OUT.read_bytes()))
    return out


if __name__ == "__main__":
    for version, trial in check()["trials"].items():
        print(
            version,
            "without repair",
            trial["events"]["reads"],
            "with repair",
            trial["periodic"]["reads"],
            "recovery ms",
            trial["periodic"]["lastRecoveryMs"],
        )
