"""Replay a guest cart against a local one-shot grant. No HTTP or delivery."""

from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import MERCHANT, Agent, integer

START = 1_893_546_000
INITIAL, CEILING = 150_000, 100_000
CURRENCY = "KRW"
SKU = "CHANGES"


def amount(row):
    """Accept a supported one-unit quote from the controlled KRW fixture."""
    if (
        isinstance(row, dict)
        and row.get("status") == "ready"
        and row.get("currency") == CURRENCY
        and integer(row.get("count"))
        and row["count"] == 1
        and integer(row.get("total"))
        and row.get("sku", SKU) == SKU
        and row.get("eligible", True) is True
        and row.get("stock", True) is True
        and type(row.get("decimals", 0)) is int
        and row.get("decimals", 0) == 0
    ):
        return row["total"]
    return None


def trial(path, total, revoked):
    now = START
    agent = Agent(path, lambda: now)
    baseline = {
        "merchant": MERCHANT,
        "sku": SKU,
        "version": 1,
        "currency": CURRENCY,
        "total": INITIAL,
        "stock": True,
        "valid_until": START + 60,
    }
    sid = agent.propose(
        baseline,
        "offline",
        approved=True,
        ceiling=CEILING,
        kind="price",
        expires=START + 60,
    )
    agent.decide(sid, baseline, 1, "setup", activate=True)
    now += 5
    agent.note_change(sid, 2)
    if revoked:
        agent.revoke(sid)
    now += 1
    agent = Agent(path, lambda: now)
    if total is None:
        # The agent requires a real price. Never substitute the earlier amount.
        decision = "withheld"
    else:
        snapshot = dict(baseline, version=2, total=total)
        decision = agent.decide(sid, snapshot, 2, "cart")
        if decision == "recorded":
            # Even a newer qualifying snapshot cannot consume this grant again.
            now += 1
            next_quote = dict(snapshot, version=3)
            if agent.decide(sid, next_quote, 3, "again") != "inactive":
                raise RuntimeError("One-shot grant remained active")
    rows = Agent(path, lambda: now).receipts()
    if len(rows) != int(decision == "recorded"):
        raise RuntimeError("Unexpected local receipt count")
    return {
        "decision": decision,
        "inbox": len(rows),
        "total": rows[0]["total"] if rows else None,
    }


def replay(controls):
    first = amount(controls["before_change"])
    observations = {
        "positive": first,
        "fee_change": amount(controls["fee_change"]),
        "stock_change": amount(controls["stock_change"]),
        "revoked": first,
    }
    result = {"initial": INITIAL, "ceiling": CEILING, "currency": CURRENCY}
    with TemporaryDirectory(prefix="ow-gate-") as folder:
        for policy in ("cached", "rechecked"):
            cases = {}
            stale = 0
            for name, current in observations.items():
                # The deliberately blind comparison never sees the final cart.
                candidate = first if policy == "cached" else current
                if first is None or first > CEILING:
                    candidate = None
                path = Path(folder) / f"{policy}-{name}.sqlite"
                case = trial(path, candidate, name == "revoked")
                cases[name] = case
                stale += case["inbox"] and case["total"] != current
            result[policy] = {
                "inbox": sum(row["inbox"] for row in cases.values()),
                "stale": stale,
                "cases": cases,
            }
    return result
