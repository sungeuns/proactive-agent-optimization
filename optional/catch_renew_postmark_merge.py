"""Offline counterfactual. Pass recorded webhook receipts through fresh SQLite watches."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from tools.offerwatch_renew_postmark_merge import Stream
from tools.offerwatch_renew_reprice import update

from . import catch_renew_postmark as study
from .catch_renew_dispatch import need, sha
from .catch_renew_postmark import plan

agent = plan.a
OUT = study.OUT.with_name("catch-renew-postmark-merge.json")
ROOT = study.capture.ROOT
TRIALS = (
    "queue_only",
    "direct_only",
    "both",
    "duplicate",
    "reordered",
    "direct_loss",
    "both_loss",
    "slow_cart",
)
WATCH = (agent.a.WATCH + "\nDemo,RP-01,63122,100000,5000\n").encode()


def arrivals(case, trial):
    sequence = case["rise"]["updates"][0][0]
    queue = []
    for p in case["packets"]:
        arm = p["arm"]
        if arm not in ("ledger", "both"):
            continue
        if (
            trial == "queue_only"
            and arm != "ledger"
            or trial == "direct_only"
            and arm != "both"
        ):
            continue
        first = p["record"][0] == sequence
        if not first and (
            trial == "both_loss" or trial == "direct_loss" and arm == "both"
        ):
            continue
        t = p["received"] + (2500 if first and trial == "reordered" else 0)
        for i in range(4 if trial == "duplicate" else 1):
            queue.append((t + 100 * i, p))
    return sorted(queue, key=lambda x: x[0])


def watch(case, trial, fmt):
    scene = case["scene"]
    joined = max(r["joined"] for r in case["lanes"])
    need(trial in TRIALS)
    stream = Stream()
    events = Counter()
    selected = []
    # Reception and cart completion are separate events. Duplicate deliveries
    # can arrive while a previous cart request is pending.
    pending = None
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / "watch.db"
        seller = root / "seller"
        with patch.object(agent, "now", lambda: joined):
            agent.enroll(db, WATCH, consent=True, minimum=plan.D)
        update(root / agent.FILE, plan.history(scene, joined // agent.a.DAY))

        def finish(task):
            due, seq = task
            if scene == "withdraw":
                agent.revoke(db)
            amount = case["fresh"][2]["bill"]["total"]
            if scene == "fee":
                amounts = {
                    r["cart"][2]["bill"]["total"] for r in case["lanes"] if r["cart"]
                }
                need(amounts == {100001})
                amount = next(iter(amounts))
            bill = (
                agent.a.CART + f"\nDemo,RP-01,63122,{seq},{due},{amount},1\n"
            ).encode()
            with patch.object(agent, "now", lambda: due):
                answer = agent.resolve(db, seller, bill)
                events["bill_" + answer["status"]] += 1
                if answer["status"] == "claimed":
                    selected.append(answer["items"][0]["revision"])
                    # Open a new transaction, even on a process-style replay.
                    need(
                        agent.resolve(db, seller, bill)
                        == {"status": "consumed", "items": []}
                    )
                    events["replay_suppressed"] += 1

        for tick, p in arrivals(case, trial):
            if pending and pending[0] <= tick:
                finish(pending)
                pending = None
            status = stream.observe(
                http=p["http"],
                at=tick,
                current=p["record"],
                prior=p["prior"],
                end=p["end"],
            )
            events["stream_" + status] += 1
            if status != "new":
                continue
            seq = p["record"][0]
            raw = plan.body([p], seq, fmt, p["arm"])
            update(seller, raw)
            with patch.object(agent, "now", lambda tick=tick: tick):
                result = agent.resolve(db, seller)
            events["read_" + result["status"]] += 1
            if result["status"] == "check":
                need(pending is None)
                pending = (tick + (2600 if trial == "slow_cart" else 250), seq)
        if pending:
            finish(pending)
    need(
        not selected
        or selected == [case["final"]["updates"][0][0]]
        and scene in plan.POSITIVE
    )
    return events


def payload():
    rows = {trial: Counter() for trial in TRIALS}
    cases = {trial: Counter() for trial in TRIALS}
    for mode in study.PINS:
        shop = study.read(mode)
        study.audit(shop, mode)
        for case in shop["runs"]:
            for trial in TRIALS:
                for fmt in ("html", "json"):
                    stats = watch(case, trial, fmt)
                    rows[trial].update(stats)
                    cases[trial][case["scene"]] += stats["bill_claimed"]
    sources = {
        name: sha((ROOT / name).read_bytes())
        for name in (
            "tools/offerwatch_renew_postmark_merge.py",
            "optional/catch_renew_postmark_merge.py",
            "research/catch-renew-postmark-merge-plan.ko.md",
        )
    }
    out = {
        "captures": study.PINS,
        "inputs": sources,
        "perTrial": {"positive": 32, "negative": 20},
        "trials": rows,
        "claimsByCase": cases,
    }
    return (json.dumps(out, indent=2, sort_keys=True) + "\n").encode()


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_bytes(data)
    need(data == OUT.read_bytes())
    print(OUT.name, sha(data))


if __name__ == "__main__":
    main()
