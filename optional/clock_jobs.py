"""Compare native one-shot timings against approved local rechecks in trace replay."""

import argparse
import heapq
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent, require
from pao.demo import offer
from pao.schedule import Schedule

REPORT = Path(__file__).resolve().parents[1] / "results/clock-jobs.json"
MARKET = "KRW-KR-all-in"


def scope(job):
    return "repeat" if job in ("duplicateA", "duplicateB") else job


def replay(trace, seconds, *, startup, read_ms=0):
    """One independent watch per scope. Callbacks wake a local permission check."""
    require(type(read_ms) is int and read_ms >= 0)
    resume = trace["resume"]
    events = [(r["begin"], scope(r["job"]), False) for r in resume["rows"]]
    starts = {scope(job): t for job, t in trace["plan"].items()}
    if startup:
        events.extend((resume["started"], sku, False) for sku in starts)
    heapq.heapify(events)

    # The synthetic clock starts on a whole second. All live openings are
    # whole seconds, so floor preserves the half-open deadline comparison.
    epoch = 1000
    now = epoch
    paths = {}
    deadlines = {}
    with TemporaryDirectory() as folder:
        for index, (sku, at) in enumerate(starts.items()):
            path = Path(folder) / f"{index}.db"
            paths[sku] = path
            agent = Agent(path, lambda now=now: now)
            base = offer(1, 120000, sku=sku, until=epoch + 3600)
            sid = agent.propose(
                base,
                "local",
                approved=True,
                kind="price",
                ceiling=100000,
                expires=epoch + 3600,
            )
            agent.decide(sid, base, 1, "setup", activate=True)
            schedule = Schedule(agent)
            schedule.approve(sid, approved=True, market=MARKET)
            changes = [at, trace["updated"]] if sku == "replace" else [at]
            for revision, opening in enumerate(changes, 1):
                start = epoch + opening // 1000
                deadlines[sku] = start + seconds
                state = schedule.suggest(
                    sid,
                    sku=sku,
                    market=MARKET,
                    revision=revision,
                    start=start,
                    end=deadlines[sku],
                )
                require(state == "scheduled")
            if sku == "revoked":
                agent.revoke(sid)

        reads = {}
        waiting = {}
        accepted = set()
        while events:
            ms, sku, returned = heapq.heappop(events)
            now = epoch + ms // 1000
            agent = Agent(paths[sku], lambda now=now: now)
            if returned:
                claim = waiting.pop(sku)
                quote = offer(2, 90000, sku=sku, until=deadlines[sku])
                status = agent.decide(claim.sid, quote, claim.minimum, "new")
                if now < claim.deadline:
                    require(status == "recorded")
                    accepted.add(sku)
                else:
                    require(status == "ineligible")
                continue
            claim = Schedule(agent).claim()
            if not claim:
                continue
            require(sku not in reads and sku != "revoked" and sku == claim.sku)
            require(claim.due <= now < deadlines[sku] == claim.deadline)
            reads[sku] = ms
            waiting[sku] = claim
            heapq.heappush(events, (ms + read_ms, sku, True))

        receipts = [
            r["sku"]
            for path in paths.values()
            for r in Agent(path, lambda now=now: now).receipts()
        ]
        require(not waiting and sorted(receipts) == sorted(accepted))
        return {
            "read_at_ms": reads,
            "inbox": len(receipts),
            "missing": sorted(set(paths) - {"revoked"} - set(receipts)),
        }


def analyze(trace):
    seed, resume, audit = (trace[k] for k in ("seed", "resume", "audit"))
    plan = trace["plan"]
    require(trace["version"] == "2026.12.12")
    require(seed["origin"] == resume["origin"] == audit["origin"])
    require(
        seed["stopped"]
        < plan["missed"]
        < resume["boot"]
        <= resume["started"]
        < plan["scheduled"]
    )
    require(
        not seed["rows"]
        and not audit["rows"]
        and not audit["before"]
        and not audit["after"]
    )
    expected = {k: v for k, v in plan.items() if k != "revoked"}
    expected["replace"] = trace["updated"]
    rows = resume["rows"]
    require(set(expected) == set(seed["after"]) == set(resume["before"]))
    require(not resume["after"] and sorted(r["job"] for r in rows) == sorted(expected))
    require(
        all(
            expected[r["job"]] == r["scheduled"] <= r["begin"] <= r["end"] for r in rows
        )
    )
    lags = {r["job"]: r["begin"] - r["scheduled"] for r in rows}
    return {
        "callback_lag_ms": lags,
        "startup_recheck_lag_ms": resume["started"] - plan["missed"],
        "active_scopes": len(set(map(scope, expected))),
        "synthetic_windows_s": {
            str(seconds): {
                "callback_only": replay(trace, seconds, startup=False),
                "callback_only_read_1s": replay(
                    trace, seconds, startup=False, read_ms=1000
                ),
                "startup_and_callback": replay(trace, seconds, startup=True),
                "startup_and_callback_read_1s": replay(
                    trace, seconds, startup=True, read_ms=1000
                ),
            }
            for seconds in [1, 4, 30, 180]
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="run pinned, isolated scheduler (~135 s), print JSON",
    )
    args = parser.parse_args()
    if args.live:
        cli = shutil.which("openclaw")
        require(
            cli and shutil.which("bwrap") and shutil.which("node"),
            "requires Linux, bwrap, Node, OpenClaw",
        )
        trace = json.loads(
            subprocess.check_output(
                ["node", str(Path(__file__).with_suffix(".cjs")), cli], timeout=240
            )
        )
        print(json.dumps({"summary": analyze(trace), "trace": trace}, indent=2))
    else:
        frozen = json.loads(REPORT.read_bytes())
        require(frozen["runs"], "missing runs")
        for run in frozen["runs"]:
            require(analyze(run["trace"]) == run["summary"], "stale report")
        print("Clock jobs replay OK")


if __name__ == "__main__":
    main()
