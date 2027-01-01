"""Replay the measured WP-CLI rows against independent Store API cart sessions."""

import hashlib
import json
import statistics
from pathlib import Path

from . import catch_renew_shelfstart_batch as reference
from .catch_renew_encore_woo_split import emit, panel, split

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-encore-woo.json"
REPLAY = OUT.with_name("catch-renew-encore-woo-replay.json")
REPLAY_PIN = "c94a238126132db9c2d89bcddb95473c7e59a558c5699171ba809341bcf2e2c6"
PLAN = ROOT / "research/catch-renew-encore-woo-plan.ko.md"
EXAMPLE = ROOT / "examples/renew-encore/woo"
PLAN_PIN = "77ea51b732da2828dc031df88b9bb6634278d550d1b2bf224c0af87564cd002b"
DATA_PIN = "04cf24f79a4815432a9d3e0d57a69bac0e7e25951c011cab9d15147c7fb3ec78"
need = panel.need


def approval(items, zone="63122"):
    return emit(panel.APPROVAL, [f"CartLab,{sku},{zone},{code}" for sku, code in items])


def scores(series, items):
    """Use Store API totals only to derive truth. Predict from seller rows."""
    before, first, missed, last = series
    need(all(x > 100000 for x in before) and all(x <= 100000 for x in first))
    true = {i for i, x in enumerate(last) if x <= 100000 < missed[i]}

    def total(row):
        return row[2] + row[3]

    rows = list(items.values())
    need(len(rows) == len(first) and all(len(r) == 4 for r in rows))
    current = {i for i, r in enumerate(rows) if r[-1][4] and total(r[-1]) <= 100000}
    seen = {i for i in current if rows[i][1][4] and total(rows[i][1]) > 100000}
    repeat = {i for i in current if total(rows[i][-1]) != total(rows[i][1])}
    direct = {i for i in current if rows[i][-2][4] and total(rows[i][-2]) > 100000}
    interval = {
        i for i in current if any(x[4] and total(x) > 100000 for x in rows[i][2:-1])
    }
    results = {}
    for name, guess in [
        ("all", current),
        ("same_price_suppressed", repeat),
        ("last_visit", seen),
        ("all_visits", direct),
        ("seller_interval", interval),
    ]:
        results[name] = [len(guess & true), len(guess - true), len(true - guess)]
    return results, true


def sweep(ids, new, history, gold):
    """Post hoc replay. Change one approved slot before visit four, after the
    high cart was observed. No fabricated price or guest cart for the new SKU."""
    lines = panel.lines(history)
    prior = emit(panel.HEADER, lines[:48])
    latest = lines[48:]
    counts = {
        name: 0
        for name in ("possible", "restart", "split15_1", "singletons", "projection")
    }
    policies = {
        "restart": [range(16)],
        "split15_1": [range(15), range(15, 16)],
        "singletons": [[i] for i in range(16)],
    }
    at = max(int(row.split(",")[4]) for row in latest)
    for j in range(16):
        requested = ids[:j] + [new] + ids[j + 1 :]
        stable, fresh, old = split(approval(ids), approval(requested[::-1]), prior)
        need(fresh == approval([new]))
        now = emit(panel.HEADER, latest[:j] + latest[j + 1 :])
        keys = panel.approval(stable)
        found = returns(panel.combine(keys, old, now, at))
        possible = {ids[k][0] for k in gold - {j}}
        need(found == possible)
        counts["possible"] += len(possible)
        counts["projection"] += len(found)
        for tag, groups in policies.items():
            hits = set()
            for group in groups:
                if j in group:
                    continue  # Only a new registration row, no high since acknowledgement.
                group_keys = panel.approval(approval([ids[k] for k in group]))
                previous = emit(
                    panel.HEADER,
                    [s for k, s in enumerate(lines[:48]) if k % 16 in group],
                )
                packet = emit(panel.HEADER, [latest[k] for k in group])
                hits.update(returns(panel.combine(group_keys, previous, packet, at)))
            need(hits <= possible)
            counts[tag] += len(hits)
    return counts


def returns(history):
    _, items = reference.roster.parse(history.decode())
    return {
        sku
        for sku, rows in items.items()
        if rows[-2][4]
        and rows[-1][4]
        and sum(rows[-2][2:4]) > 100000 >= sum(rows[-1][2:4])
    }


def audit(d):
    reference.keys(d, 16)
    ids = d["ids"]
    need(d["new"][0] == "SKU-NEW" and d["new"][1] not in {p for _, p in ids})
    changed = ids[:-1] + [d["new"]]
    allow = {
        "fixed": approval(ids),
        "early": approval(ids[:-1]),
        "retain": approval(ids[:-1]),
        "tail": approval(ids[-1:]),
        "new": approval(changed[-1:]),
        "restart": approval(changed[::-1]),
        "other": approval(changed, "04524"),
    }
    need(d["removed"] == [1, 0, True] and d["fork_ns"] > 0)
    for tag in ["reverse", "changed"]:
        rc, n, held = d[tag]
        need(rc == 0 and n > 0 and held is False)
    records = {}
    all_totals = []
    costs = {}
    last = 0
    need(len(d["frames"]) == 6)
    for i, frame in enumerate(d["frames"] + [d["other"]], 1):
        counts = [1, 1, int(i == 5)]
        if i <= 6:
            need(frame["edit"]["counts"] == counts and frame["edit"]["at"] > last)
            last = frame["edit"]["at"]
        if i == 5:
            stable, fresh, archive = split(
                allow["fixed"], allow["restart"], records["fixed"]
            )
            need(stable == allow["retain"] and fresh == allow["new"])
            records["retain"] = archive
        if i == 7:
            need(
                split(allow["fixed"], allow["other"], records["fixed"])
                == (None, allow["other"], None)
            )
        expected = {}
        for j, (sku, _) in enumerate(ids if i <= 4 else changed):
            unit = 98000 if i == 1 or (i == 3 and j < 8) else 96000
            expected[sku] = [
                95000 if sku == "SKU-NEW" else unit,
                4000 + int(i == 5),
                int(not (i == 5 and j == 0)),
            ]
        order = (
            ["fixed", "early", "tail"]
            if i <= 4
            else ["early", "retain", "new", "restart"]
            if i <= 6
            else ["other"]
        )
        need(set(order) == frame["reads"].keys())
        for tag in order[:: 1 if i % 2 else -1]:
            row = frame["reads"][tag]
            rev = 1 if tag == "other" else i - 4 if tag in ("new", "restart") else i
            keys = panel.approval(allow[tag])
            packet = reference.capture(
                row, keys, [expected[k[1]] for k in keys], "shared", rev, last
            )
            last = row["saved"]
            need(row["end"] <= last and row["elapsed"] >= row["ns"] > 0)
            records[tag] = panel.combine(keys, records.get(tag), packet, last)
            need(row["bytes"] == len(records[tag]))
            costs.setdefault(tag, []).append(row["elapsed"])
        totals = []
        for oracle, item in zip(frame["carts"], expected.values(), strict=True):
            last = reference.guest(oracle, item, counts, last)
            totals.append(oracle["cart"][-1] if item[2] else None)
        all_totals.append(totals)
    history = records["fixed"]
    _, items = reference.roster.parse(history.decode())
    need(list(items) == [sku for sku, _ in ids])
    result, gold = scores(all_totals[:4], items)
    need(gold == set(range(8)))
    need(
        all_totals[4] == [None] + [100001] * 14 + [99001]
        and all_totals[5] == all_totals[6] == [100000] * 15 + [99000]
    )
    limits = emit("sku,budget_krw", [f"{sku},100000" for sku, _ in ids])
    need(
        split(allow["fixed"], approval(ids[::-1]), history)
        == (allow["fixed"], None, history)
    )
    recovered = {
        tag: returns(records[tag]) for tag in ("restart", "retain", "early", "new")
    }
    need(not recovered["new"])
    need(
        recovered["restart"]
        == recovered["retain"]
        == recovered["early"]
        == {sku for sku, _ in ids[1:-1]}
    )

    def ms(values):
        return round(statistics.median(values) / 1e6, 3)

    def pair(a, b):
        return ms([x + y for x, y in zip(a, b, strict=True)])

    return {
        "counterfactual": sweep(ids, d["new"], history, gold),
        "fee_reentry": {tag: len(group) for tag, group in recovered.items()},
        "carts": sum(map(len, all_totals)),
        "reentry_tp_fp_fn": result,
        "retained_rows": len(panel.lines(archive)),
        "projection_ms": ms([d["fork_ns"]]),
        "unchanged_median_ms": {
            "fixed": ms(costs["fixed"]),
            "split": pair(costs["early"][:4], costs["tail"]),
        },
        "changed_median_ms": {
            "restart": ms(costs["restart"]),
            "split": pair(costs["early"][4:], costs["new"]),
            "projected": pair(costs["retain"], costs["new"]),
        },
        "successful_collects": sum(map(len, costs.values())),
    }, {"current.csv": history, "limits.csv": limits}


def verify():
    for source, pin in [(PLAN, PLAN_PIN), (OUT, DATA_PIN), (REPLAY, REPLAY_PIN)]:
        need(hashlib.sha256(source.read_bytes()).hexdigest() == pin)
    report, examples = audit(json.loads(OUT.read_bytes()))
    repeated, second = audit(json.loads(REPLAY.read_bytes()))
    need(
        second["current.csv"] != examples["current.csv"]
        and second["limits.csv"] == examples["limits.csv"]
    )
    for key, value in report.items():
        if not key.endswith("_ms"):
            need(value == repeated[key])
    report["carts_across_runs"] = report["carts"] + repeated["carts"]
    report["repeated_timings"] = {
        k: v for k, v in repeated.items() if k.endswith("_ms")
    }
    for name, raw in examples.items():
        need((EXAMPLE / name).read_bytes() == raw)
    return report


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True, indent=2))
