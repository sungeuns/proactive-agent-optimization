"""Offline contention and ordering controls for the existing one-grant rehearsal."""

import json
import multiprocessing
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from pao.core import MERCHANT, Agent
from tools.variant_once import Once
from tools.variants import candidates, parse, render, require, stamp

COUNTS = (2, 10, 32, 100)
PREFERENCES = ("total", "priority")
SCENARIOS = (
    "batch",
    "serial_parts",
    "race_batch",
    "race_parts",
    "revoked",
    "race_revoke",
)
END = "2027-01-01T01:00:00Z"
NOW = stamp(END) - 600


def clock():
    return NOW


def family(n, preference):
    require(n in COUNTS and preference in PREFERENCES)
    rows = [
        {
            "sku": f"LAB-{i:03}",
            "size": f"S{i:03}",
            "stock": True,
            "price": 98000 - 100 * i,
        }
        for i in range(1, n + 1)
    ]
    local = {
        "synthetic_approved": True,
        "group": "LAB",
        "allowed": [r["sku"] for r in rows],
        "sizes": {r["sku"]: r["size"] for r in rows},
        "ceiling": 99000,
        "coupon": 2500,
        "expires": "2027-01-01T02:00:00Z",
        "preference": preference,
    }
    seller = {
        "revision": 2,
        "group": "LAB",
        "until": END,
        "items": rows,
        "terms": {"fee": 1500, "minimum": 110000, "before_coupon": False},
    }
    quotes = [
        {
            "status": "ready",
            "sku": r["sku"],
            "count": 1,
            "currency": "KRW",
            "decimals": 0,
            "tax": 0,
            "coupon_applied": True,
            "shipping": 1500,
            "discount": 2500,
            "total": r["price"] - 1000,
        }
        for r in rows
    ]
    doc = parse(render(seller, True))
    require(doc == seller and len(candidates(local, doc)) == n)
    return local, doc, quotes


def independent(n):
    """Separate approvals deliberately produce separate subscriptions."""
    local, _, quotes = family(n, "total")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "agent.db"
        agent = Agent(path, clock)
        for q in quotes:
            baseline = {
                "merchant": MERCHANT,
                "sku": q["sku"],
                "version": 1,
                "currency": "KRW",
                "total": 115000,
                "stock": True,
                "valid_until": NOW + 600,
            }
            sid = agent.propose(
                baseline,
                "lab",
                approved=True,
                ceiling=local["ceiling"],
                kind="price",
                expires=NOW + 600,
            )
            require(
                agent.decide(sid, baseline, 1, "init", activate=True) == "duplicate"
            )
            current = dict(baseline, version=2, total=q["total"])
            require(agent.decide(sid, current, 2, "sale") == "recorded")
            require(agent.decide(sid, current, 2, "retry") == "inactive")
        receipts = Agent(path, clock).receipts()
        require(
            len(receipts) == n and {r["sku"] for r in receipts} == set(local["allowed"])
        )
        return len(receipts)


def replay(path, doc, quotes, receipt):
    state = "complete" if receipt else "revoked"
    require(Once(path, clock).receipt() == receipt)
    require(Once(path, clock).accept(doc) == state)
    require(Once(path, clock).decide(doc, quotes) == state)
    require(not Once(path, clock).revoke())
    require(Once(path, clock).receipt() == receipt)


def trial(n, preference, scenario, *, spawn=False):
    require(scenario in SCENARIOS)
    local, doc, quotes = family(n, preference)
    ideal = quotes[-1] if preference == "total" else quotes[0]
    require(candidates(local, doc)[0] == ideal["sku"])
    with TemporaryDirectory() as folder:
        path = Path(folder) / "once.db"
        Once(path, clock).start(local)
        require(Once(path, clock).accept(doc) == "open")
        if scenario in ("race_batch", "race_revoke", "batch"):
            inputs = [quotes] * (1 if scenario == "batch" else n)
        else:
            inputs = [[q] for q in (quotes if preference == "total" else quotes[::-1])]
        if scenario == "revoked":
            require(Once(path, clock).revoke())
        if scenario == "race_revoke":
            inputs.append(None)
        if scenario.startswith("race_"):
            gate = Barrier(len(inputs), timeout=20)

            def worker(part):
                gate.wait()
                if part is None:
                    return "cancelled" if Once(path, clock).revoke() else "too_late"
                return Once(path, clock).decide(doc, part)

            with ThreadPoolExecutor(max_workers=len(inputs)) as workers:
                outcomes = list(workers.map(worker, inputs))
        else:
            outcomes = [Once(path, clock).decide(doc, part) for part in inputs]
        receipt = Once(path, clock).receipt()
        cancelled = scenario == "revoked" or "cancelled" in outcomes
        expected = (
            Counter({"revoked": n})
            if cancelled
            else Counter({"recorded": 1, "complete": min(n, len(inputs)) - 1})
        )
        if scenario == "race_revoke":
            expected["cancelled" if cancelled else "too_late"] += 1
        require(Counter(outcomes) == expected and bool(receipt) != cancelled)
        result = {
            "size": n,
            "preference": preference,
            "scenario": scenario,
            "outcomes": dict(sorted(Counter(outcomes).items())),
            "ideal": ideal["sku"],
            "sku": None,
            "spawn": spawn,
        }
        if receipt:
            winner = inputs[outcomes.index("recorded")]
            picked = next(q for q in winner if q["sku"] == receipt["sku"])
            require(
                receipt
                == {
                    "sku": picked["sku"],
                    "total": picked["total"],
                    "revision": doc["revision"],
                    "until": stamp(END),
                }
            )
            if scenario in ("race_batch", "race_revoke", "batch"):
                require(picked == ideal)
            elif scenario == "serial_parts":
                require(picked != ideal)
            result.update(
                sku=picked["sku"], total=picked["total"], miss=picked != ideal
            )
        if spawn:
            proc = multiprocessing.get_context("spawn").Process(
                target=replay, args=(path, doc, quotes, receipt)
            )
            proc.start()
            proc.join(30)
            if proc.is_alive():
                proc.terminate()
                proc.join()
            require(proc.exitcode == 0)
        else:
            replay(path, doc, quotes, receipt)
        return result


def boundary(n):
    local, doc, quotes = family(n, "total")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "boundary.db"
        case = Once(path, clock)
        case.start(local)
        old = dict(doc, revision=1)
        require(case.accept(old) == "open" and case.accept(doc) == "open")
        require(case.accept(old) == "behind" and case.decide(old, quotes) == "behind")
        ticks = iter([NOW, stamp(END)])
        require(Once(path, lambda: next(ticks)).decide(doc, quotes) == "expired")
        require(Once(path, lambda: stamp(END)).decide(doc, quotes) == "expired")
        require(case.receipt() is None)
        return {
            "older_revision_held": True,
            "commit_at_deadline_rolled_back": True,
            "at_deadline_held": True,
        }


def run():
    return {
        "independent_receipts": [independent(n) for n in COUNTS],
        "boundaries": [boundary(n) for n in COUNTS],
        "trials": [
            trial(n, p, s, spawn=(n == 100))
            for n in COUNTS
            for p in PREFERENCES
            for s in SCENARIOS
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
