"""Validate the two-panel event experiment. Use --replay to reread local source data."""

import argparse
import json

from tools.sale_times import unique

from . import catch_trial as trial
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

PIN = "a6c7f7cd9e66c54b7e37a24626ce9b74dbd3c7aded8a60dcbd4766b1d632e148"


def check_panel(panel, prior):
    meta = panel["meta"]
    exact(meta, prior["meta"])
    results = panel["results"]
    fees = panel["fees"]
    exact(sorted(fees), sorted(trial.METHODS))
    exact(sorted(results), sorted(k for k, _ in trial.schedules(168)))
    ideal = results["online"]
    n = ideal["target"]
    short = ideal["short_or_final"]
    shops = ideal["eligible_shops"]
    need(0 < shops <= n and 0 < short < n)
    prev = prior["delays"]["2"]
    exact(n, prev["totals"]["target"])
    exact(ideal["periodic"]["valid"], prev["methods"]["html_waiting"]["valid"])
    exact(ideal["periodic"]["unsupported"], prev["methods"]["html_waiting"]["unproven"])
    exact(ideal["history"]["valid"], prev["totals"]["reachable"])
    for key, size in (("hourly", 167), ("periodic", 84), ("history", 84)):
        exact(
            fees[key],
            {
                "packets": size * meta["shops"],
                "rows": size * meta["watches"],
                "at_eligible_shops": size * shops,
            },
        )
    for key, target in (("instant", "bundle"), ("repeat", "matched")):
        for attribute in ("packets", "at_eligible_shops"):
            exact(fees[key][attribute], fees[target][attribute])
    for a, b in zip(("instant", "bundle"), ("bundle", "repeat"), strict=True):
        for prop in ("bytes", "packets", "rows", "at_eligible_shops"):
            need(0 < fees[a][prop] <= fees[b][prop])
        need(
            shops
            <= fees[a]["publishing_shops"]
            == fees[b]["publishing_shops"]
            <= meta["shops"]
        )
    for label, row in results.items():
        exact(sorted(row), sorted((*trial.COUNTS, *trial.METHODS)))
        exact(
            [row[k] for k in ("target", "eligible_shops", "short_or_final")],
            [n, shops, short],
        )
        need(all(type(row[k]) is int and row[k] >= 0 for k in trial.COUNTS))
        for arm in trial.METHODS:
            value = row[arm]
            exact(sorted(value), ["shops", "unsupported", "valid"])
            need(
                0 <= value["shops"] <= min(shops, value["valid"])
                and value["valid"] <= n
            )
            need(value["unsupported"] >= 0)
            if arm not in ("hourly", "periodic"):
                need(value["unsupported"] == 0)
        instant = row["instant"]["valid"]
        exact(
            instant + row["rescued"] + row["ended_or_final"] + row["offline_again"], n
        )
        exact(row["recovered"], row["rescued"])
        exact(instant + row["rescued"], row["repeat"]["valid"])
        exact(instant + row["bundled"], row["bundle"]["valid"])
        need(row["other_product"] <= row["bundled"] <= row["rescued"])
        if not label.startswith("loss2"):
            need(not row["offline_again"])
        if label == "online":
            for arm in ("hourly", *trial.EVENTS):
                exact(row[arm], {"shops": shops, "valid": n, "unsupported": 0})
    # Across every phase, each entry sees exactly one or two starting outages.
    for width in (1, 2):
        group = [v for k, v in results.items() if k.startswith(f"loss{width}_")]
        exact(sum(r["instant"]["valid"] for r in group), 3 * width * n)
        exact(sum(r["ended_or_final"] for r in group), width * short)
        exact(sum(r["recovered"] for r in group), n - short)
        exact(sum(r["offline_again"] for r in group), (width - 1) * (n - short))


def read():
    raw = trial.FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(canonical(doc) == raw and digest(raw) == PIN)
    exact(doc["sources"], trial.sources())
    old = trial.retail.previous.read()["panels"]
    exact(sorted(doc["panels"]), sorted(old))
    for year, panel in doc["panels"].items():
        check_panel(panel, old[year])
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(trial.collect(), doc)
    for year, panel in doc["panels"].items():
        print(year, panel["results"]["online"]["target"], "opportunities")
        for method in trial.METHODS:
            counts = [
                row[method]["valid"]
                for k, row in panel["results"].items()
                if k.startswith("loss1_")
            ]
            print(method, panel["fees"][method]["packets"], "packets", counts)
