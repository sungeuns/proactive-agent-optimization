"""Replay an isolated option-change trial. No installation or network by default."""

import json
import sys
import tempfile
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import offerwatch_renew_lotbell as lot
from tools import offerwatch_renew_lotsync as sync

ROOT = Path(__file__).resolve().parents[1]
PHP = Path(__file__).with_suffix(".php").resolve()
RESULT = ROOT / "results/measured/catch-renew-lotsync-hook.json"


def run(mode):
    if mode not in ("a", "b"):
        raise ValueError("unknown run")
    from optional import catch_renew_clerk_live as lab
    from tests.test_catch_renew_rulebell_woo import SEED

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="h") as root:
        folder = Path(root) / "tmp"
        folder.mkdir()
        tmp = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=folder, prefix=kw["prefix"]
            )
        )
        with (
            patch.object(lab.runtime, "tempfile", tmp),
            lab.store(Path(root)) as (_, call),
        ):

            def invoke(script):
                p = call("eval", script)
                if p.returncode or p.stderr:
                    raise RuntimeError("isolated WooCommerce probe failed")
                return p.stdout.strip()

            if invoke(SEED) != b"ready":
                raise RuntimeError("seed failed")

            def sample(op):
                return json.loads(
                    invoke(f'$mode="{op}";require {json.dumps(str(PHP))};')
                )

            return {**sample(mode), "restart": sample("restart")}


PIN = "5de78c49bfa7a299311dd7f2816bdd4a7744b6691f086b8659812423e646d972"
SKUS = ["OW-Q", "OW-S"]
ALL = list(lot.PAIRS)
MENUS = {
    "open": ALL,
    "cap3": ALL[:-1],
    "min3": ALL[1:],
    "even": ["11", "22"],
    "four": ["22"],
    "each2": ["22"],
    "each1": ["11"],
    "triple": ["12", "21"],
    "other": None,
    None: None,
}
STOCK = {
    "relation": "separate",
    "items": [
        {"sku": sku, "unit": price, "left": 4}
        for sku, price in zip(SKUS, [96000, 97000], strict=True)
    ],
}
CONTROLS = {"parent", "variant", "noise"}
RULES = {
    "open": ["yes", 1, 4, 1],
    "cap3": ["yes", 1, 3, 1],
    "min3": ["yes", 3, 4, 1],
    "even": ["yes", 2, 4, 2],
    "triple": ["yes", 3, 3, 3],
    "four": ["yes", 4, 4, 4],
    "each2": ["no", 2, 2, 2],
    "each1": ["no", 1, 1, 1],
}


def need(test):
    if not test:
        raise ValueError("invalid isolated option trial")


def local(row):
    # Synthetic replacement IDs. The PHP projection already verified parent and children.
    product = None
    if row["fields"] is not None:
        scope, lo, hi, step = row["fields"]
        product = {
            "id": 1,
            "variations": [2, 3],
            "type": "variable",
            "combine_variations": scope,
            "min_quantity": lo,
            "max_quantity": hi,
            "group_of_quantity": step,
        }
    return {
        "product": product,
        "stock": row["stock"],
        "variations": [
            {"id": i + 2, "sku": sku, "parent_id": 1} for i, sku in enumerate(SKUS)
        ],
    }


def check_trial(trial, mode):
    need(set(trial) == {"versions", "rows", "restart"} and mode in ("a", "b"))
    need(trial["versions"][:2] == ["7.2", "11.4.1"])
    series = ["cap3", "min3", "even", "four", "each2", "each1", "triple", "other"]
    if mode == "b":
        series.reverse()
    steps = [
        "open",
        "parent",
        "variant",
        "noise",
        "open",
        "even",
        "open",
        "other",
        "open",
        "delete",
        "delete",
        "open",
        *series,
        "open",
        "open",
        "even",
        "open",
        "delete" if mode == "a" else "each2",
    ]
    old = None
    rev = 0
    previous_us = 0
    for step, row in zip(steps, trial["rows"], strict=True):
        need(
            set(row)
            == {
                "step",
                "rule",
                "fields",
                "errors",
                "events",
                "product",
                "modified",
                "rev",
                "stock",
            }
        )
        expected = old if step in CONTROLS else None if step == "delete" else step
        need(step == row["step"] and expected == row["rule"] and STOCK == row["stock"])
        need(type(row["modified"]) is bool)
        if step in ("parent", "variant"):
            update = "woocommerce_update_product" + (
                "_variation" if step == "variant" else ""
            )
            need(row["product"] == [update, "woocommerce_after_product_object_save"])
        else:
            need(not row["modified"] and row["product"] == [])
        events = row["events"]
        if expected == old:
            need(events == [])
        else:
            rev += 1
            stem = "add" if old is None else "delete" if expected is None else "update"
            after = "added" if stem == "add" else stem + "d"
            need(len(events) == 2)
            for event, name, state in zip(
                events, [stem, after], [old, expected], strict=True
            ):
                tag, value, us = event
                need(
                    tag == name + "_option"
                    and value == state
                    and type(us) is int
                    and us >= previous_us
                )
                previous_us = us
        need(type(row["rev"]) is int and row["rev"] == rev)
        need(row["fields"] == RULES.get(expected))
        menu = lot.publish(local(row), SKUS)
        need(menu["allowed"] == MENUS[expected])
        if expected is None:
            need(row["errors"] is None)
        elif expected == "other":
            need(row["errors"] == ["lotbell_foreign"])
        else:
            need(
                row["errors"]
                == ([] if "21" in menu["allowed"] else ["lotbell_quantity"])
            )
        old = expected
    need(
        trial["restart"]
        == {k: trial["rows"][-1][k] for k in ("rule", "rev", "fields", "stock")}
    )


def verdict(rule):
    menu = MENUS[rule]
    return "review" if menu is None else "possible" if "21" in menu else "short"


def phase_losses(times, releases):
    """Exact uniform-phase mean for retaining only the first update per bin."""
    losses = Counter()
    for width in (10, 50, 100, 250, 1000):
        period = 1000 * width
        for i in range(1, len(times)):
            gap = times[i] - times[i - 1]
            need(gap >= 0)
            miss = max(0, period - gap) / period
            losses[f"phase_{width}ms_miss"] += miss
            if i in releases:
                losses[f"phase_{width}ms_miss_release"] += miss
    return losses


def observed(trial):
    """Adjacent-state ablations start with the correct prior state each time."""
    stats = Counter()
    rows = trial["rows"]
    edits = [row for row in rows if row["events"]]
    seconds = [row["events"][1][2] // 1_000_000 for row in edits]
    stats.update(
        steps=len(rows),
        edits=len(edits),
        seconds=len(set(seconds)),
        noops=sum(not row["events"] and row["step"] not in CONTROLS for row in rows),
        product_controls=sum(bool(row["product"]) for row in rows),
        known_carts=sum(r["fields"] is not None for r in rows),
        foreign=sum(r["rule"] == "other" for r in rows),
        absent=sum(r["rule"] is None for r in rows),
    )
    for row in edits:
        stats[row["events"][1][0]] += 1
    releases = set()
    for i in range(1, len(edits)):
        prior, row = edits[i - 1], edits[i]
        prev, now = prior["rule"], row["rule"]
        before, current = verdict(prev), verdict(now)
        stats["menu_changes"] += MENUS[prev] != MENUS[now]
        stats["release"] += before == "short" and current == "possible"
        if before == "short" and current == "possible":
            releases.add(i)
        stats["known_block"] += before == "possible" and current == "short"
        stats["unknown"] += current == "review"
        stats["after_unknown"] += before == "review" and current == "possible"
        if current != before:
            stats["decision_changes"] += 1
        methods = {
            "product": bool(row["product"]),
            "second_first": seconds[i] != seconds[i - 1],
            "second_last": i == len(edits) - 1 or seconds[i] != seconds[i + 1],
            "update_only": row["events"][1][0] == "updated_option",
            "serial": row["rev"] > prior["rev"],
        }
        for method, refresh in methods.items():
            stats[method + "_miss_menu"] += not refresh and MENUS[prev] != MENUS[now]
            stats[method + "_miss_state"] += not refresh and current != before
            stats[method + "_miss_release"] += (
                not refresh and before == "short" and current == "possible"
            )
            stats[method + "_unwithdrawn"] += (
                not refresh and before == "possible" and current != "possible"
            )
    stats.update(phase_losses([row["events"][1][2] for row in edits], releases))
    return stats


def replay(trial):
    """Use synthetic ordered ticks for transport, never as latency measurements."""
    report = Counter()
    publisher = sync.Publisher("TEST", SKUS)
    watcher = sync.Watch("TEST", SKUS, 2, 1, 0, 289000)
    delivered = []
    for tick, row in enumerate(trial["rows"], 1):
        frame, changed = publisher.publish(local(row), tick)
        if changed:
            delivered.append(frame)
        outcome = watcher.step(tick, frame if changed else None)
        need(outcome["verdict"] == verdict(row["rule"]))
        report[outcome["action"]] += 1
    report["sequences"] = len(delivered)
    need(delivered[-1]["seq"] == len(delivered))
    # Drop the final post-change notification, then re-read in a new PHP process.
    late = sync.Watch("TEST", SKUS, 2, 1, 0, 289000)
    for frame in delivered[:-1]:
        late.step(frame["observed"], frame)
    need(late.visible)
    report["missed_tail_visible"] += late.step(tick)["visible"]
    # A lease bounds exposure when a refresh fails. Expiry cannot prove denial.
    expired = deepcopy(late)
    due = delivered[-2]["observed"] + sync.MAX_AGE
    need(expired.step(due - 1)["visible"])
    stale = expired.step(due)
    report["timeout_review"] += (
        stale["action"] == "withdraw" and stale["verdict"] == "review"
    )
    recovered = sync.Publisher("TEST", SKUS, delivered[-1])
    final, changed = recovered.publish(local(trial["restart"]), tick + 1)
    need(not changed and final["seq"] == delivered[-1]["seq"])
    report["tail_repaired"] += late.step(tick + 1, final)["action"] == "withdraw"
    outcome = late.step(tick + 2, delivered[-2])
    report["older_ignored"] += outcome["source"] == "older" and not outcome["visible"]
    # A fresh read after open -> even -> open restores only present information.
    skipped = sync.Watch("TEST", SKUS, 2, 1, 0, 289000)
    skipped.step(1, delivered[0])
    result = skipped.step(delivered[2]["observed"], delivered[2])
    need(
        result["gap"] == 1 and not result["visible"] and result["verdict"] == "possible"
    )
    report["hidden_round_trips"] += 1
    return report


def frozen():
    raw = RESULT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def analyze(trials):
    summary = Counter()
    for mode, trial in zip("ab", trials, strict=True):
        check_trial(trial, mode)
        summary.update(observed(trial))
        summary.update(replay(trial))
    need(summary["sequences"] == summary["menu_changes"] + 2)
    need(summary["display"] == summary["release"] == summary["withdraw"])
    for key in (
        "tail_repaired",
        "timeout_review",
        "older_ignored",
        "missed_tail_visible",
    ):
        need(summary[key] == 2)
    return {key: round(n, 4) for key, n in summary.items()}


if __name__ == "__main__":
    args = sys.argv[1:]
    if args not in ([], ["--live"]):
        sys.exit("usage: python3 -B -S -m optional.catch_renew_lotsync_hook [--live]")
    data = [run(mode) for mode in "ab"] if args else frozen()
    print(json.dumps(analyze(data), sort_keys=True, indent=2))
