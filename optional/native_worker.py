"""Two short-lived processes sharing a private local agent store."""

import json
import sys
import time
from pathlib import Path

from optional.native_merchant import discover
from pao.core import MERCHANT, Agent, Merchant, require
from pao.schedule import Schedule

MARKET = "KRW-KR-all-in"
DELAY = 150


def now():
    return time.time_ns() // 1_000_000


def second():
    return now() // 1000


def change(store, version, total, until):
    store.change(
        {
            "sku": "Q",
            "merchant": MERCHANT,
            "currency": "KRW",
            "stock": True,
            "version": version,
            "valid_until": until,
            "total": total,
        }
    )


def setup(folder, origin, announced, offset, reverse, expires=None):
    """The observer can see the displayed interval. Save only what a reader returned."""
    observations = discover(announced, announced + 2, observed=second())
    store = Merchant(folder / "seller.sqlite", second)
    baseline = store.read("Q")
    require(baseline["total"] == 900000)
    rows = []
    for i, item in enumerate(observations):
        agent = Agent(folder / f"agent-{i}.sqlite", second)
        sid = agent.propose(
            baseline,
            "local-only",
            approved=True,
            ceiling=700000,
            kind="price",
            expires=expires if expires is not None else origin + 16,
        )
        require(agent.decide(sid, baseline, 1, "setup", activate=True) == "duplicate")
        calendar = Schedule(agent)
        calendar.approve(sid, approved=True, market=MARKET, offset=offset)
        if item["start"] is not None:
            result = calendar.suggest(
                sid,
                sku=item["sku"],
                market=MARKET,
                revision=1,
                start=item["start"],
                end=item["end"],
            )
            require(result == "scheduled", "discovery finished too late")
        rows.append({"sub": sid, "fallback": origin + 8, "rank": -i if reverse else i})
    (folder / "pending.json").write_text(json.dumps(rows), encoding="utf-8")
    print(json.dumps(observations), flush=True)


def restore(folder):
    store = Merchant(folder / "seller.sqlite", second)
    jobs = []
    for i, item in enumerate(json.loads((folder / "pending.json").read_text())):
        agent = Agent(folder / f"agent-{i}.sqlite", second)
        cal = Schedule(agent)
        due = cal.next_due()
        jobs.append(
            (
                due or item["fallback"],
                item["rank"],
                i,
                due is not None,
                item["sub"],
                agent,
                cal,
            )
        )
    return store, jobs


def resume(folders):
    """Load the jobs without the seller pages or the campaign plan."""
    pending = []
    for group, folder in enumerate(folders):
        store, jobs = restore(folder)
        for due, rank, *job in jobs:
            pending.append((due, group, rank, store, job))
    print(json.dumps({"ready": now()}), flush=True)
    for due, group, _, store, job in sorted(pending):
        i, scheduled, sid, agent, cal = job
        wait = due * 1000 + DELAY - now()
        if wait > 0:
            time.sleep(wait / 1000)
        if scheduled:
            ticket = cal.claim()
            require(ticket is not None and ticket.sid == sid and ticket.due == due)
        read = now()
        current = store.read("Q")
        if scheduled:
            current["valid_until"] = min(current["valid_until"], ticket.deadline)
        status = agent.decide(sid, current, 1, "single")
        inbox = agent.receipts()
        require(len(inbox) == int(status == "recorded"))
        payload = None
        if inbox:
            receipt = inbox[0]
            require(
                receipt["sub"] == sid
                and receipt["sku"] == "Q"
                and receipt["currency"] == "KRW"
                and receipt["stock"]
                and receipt["total"] == 700000
            )
            payload = receipt["valid_until"] * 1000
        print(
            json.dumps(
                {
                    "index": i,
                    **({"group": group} if len(folders) > 1 else {}),
                    "scheduled": scheduled,
                    "due": due * 1000,
                    "read": read,
                    "revision": current["version"],
                    "decision": status,
                    "committed": now() if inbox else None,
                    "payload_until": payload,
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    cmd, base, *args = sys.argv[1:]
    if cmd == "setup":
        setup(Path(base), *map(int, args))
    elif cmd == "resume":
        resume([Path(base)])
    elif cmd == "cohort":
        resume(sorted(Path(base).glob("case-*")))
    else:
        raise SystemExit("Only the internal setup and resume roles are defined")
