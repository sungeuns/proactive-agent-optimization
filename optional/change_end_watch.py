"""Reopen one-shot SQLite watches at observed Woo wall times, with no network."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent
from pao.demo import offer

from .woo.change_end import AUDIT, LIMIT, OUT, ROOT, active, epoch, score
from .woo.start_fields import require

REPORT = ROOT / "results/change-end-watch.json"
CASES = {
    # First wake, SKU. Distinct synthetic grants, never renewals of completed ones.
    "sent_extend": ("initial", "END-EXTEND"),
    "sent_shorten": ("initial", "END-SHORTEN"),
    "sent_cancel": ("initial", "END-CANCEL"),
    "awake_fresh": ("old_before_tick", "END-EXTEND"),
    "awake_cached": ("old_before_tick", "END-EXTEND"),
    "expired_grant": ("old_before_tick", "END-EXTEND"),
    "revoked_grant": ("old_before_tick", "END-EXTEND"),
    "over_limit": ("old_before_tick", "END-HIGH"),
    "next_original_only": ("next_campaign", "END-EXTEND"),
    "next_any_sale": ("next_campaign", "END-EXTEND"),
}
WAKES = (
    "initial",
    "corrected",
    "short_before_tick",
    "old_before_tick",
    "extended_before_tick",
    "next_campaign",
)


def same_period(first, row):
    a, b = first["ld_bounds"][0], row["ld_bounds"][0]
    return first["id"] == row["id"] and bool(a and b and epoch(a) == epoch(b))


def opened_card(receipt, sku, first, row, at):
    """Read-only comparison on a user's separate explicit view of a historical card."""
    if (
        receipt["sku"] != sku
        or not same_period(first, row)
        or not active(row["ld_bounds"], at)
        or row["cart_krw"] != receipt["total"]
        or row["cart_krw"] > LIMIT
        or row["store_on_sale"] is not True
    ):
        return None
    return epoch(row["ld_bounds"][1])


def replay(store):
    score(store)
    old, stages = store["old"], store["stages"]
    first = stages["initial"]["items"]
    grants, history = {}, {}
    with TemporaryDirectory(prefix="ow-end-watch-") as root:
        db = Path(root) / "inbox.sqlite"
        now = old - 100
        agent = Agent(db, lambda t=now: t)
        for name, (_, sku) in CASES.items():
            # Enrollment and consent are explicit synthetic fixtures. All subsequent
            # prices, active bounds and clock readings come from the actual store.
            baseline = offer(1, total=140000, sku=sku, until=old)
            grant = agent.propose(
                baseline,
                "offline",
                approved=True,
                ceiling=LIMIT,
                kind="price",
                expires=old if name == "expired_grant" else old + 120,
            )
            agent.decide(grant, baseline, 1, "setup", activate=True)
            grants[name] = grant
            history[name] = {"decisions": {}, "receipt": None}
            if name.startswith("sent_"):
                history[name]["opened_card_end_s"] = {}
        for version, phase in enumerate(WAKES, 2):
            stage = stages[phase]
            now = old + stage["completed_ms"] // 1000
            # Reload the identical database per wake. No long-lived in-memory Agent.
            agent = Agent(db, lambda t=now: t)
            if phase == "corrected":
                agent.revoke(grants["revoked_grant"])
            for name, (start, sku) in CASES.items():
                if WAKES.index(start) > WAKES.index(phase):
                    continue
                grant = grants[name]
                row = stage["items"][sku]
                if (
                    row["ld_bounds"] != [None, None]
                    and name != "next_any_sale"
                    and not same_period(first[sku], row)
                ):
                    decision = "scope_blocked"
                else:
                    end = row["ld_bounds"][1]
                    if name == "awake_cached" and end:
                        end = first[sku]["ld_bounds"][1]
                    # A missing bound cannot authorize a positive decision.
                    snapshot = offer(
                        version,
                        total=row["cart_krw"],
                        sku=sku,
                        until=epoch(end) if end else now,
                    )
                    agent.note_change(grant, version)
                    decision = agent.decide(grant, snapshot, version, "wake_" + phase)
                history[name]["decisions"][phase] = decision
            receipts = {r["sub"]: r for r in agent.receipts()}
            for name, grant in grants.items():
                if grant not in receipts:
                    require(history[name]["receipt"] is None, "Missing prior receipt")
                    continue
                r = receipts[grant]
                evidence = {
                    "event": r["event_id"],
                    "received_s": r["received"] - old,
                    "total_krw": r["total"],
                    "end_s": r["valid_until"] - old,
                }
                require(
                    history[name]["receipt"] in (None, evidence),
                    "Mutated one-shot receipt",
                )
                history[name]["receipt"] = evidence
                if name.startswith("sent_"):
                    sku = CASES[name][1]
                    end = opened_card(r, sku, first[sku], stage["items"][sku], now)
                    history[name]["opened_card_end_s"][phase] = (
                        None if end is None else end - old
                    )
        return history


def experiment():
    return {
        file.stem: {
            zone: replay(store)
            for zone, store in json.loads(file.read_bytes())["stores"].items()
        }
        for file in (OUT, AUDIT)
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = json.dumps(experiment(), indent=2, sort_keys=True) + "\n"
    if args.save:
        REPORT.write_text(result, encoding="utf8")
    else:
        print(result, end="")
