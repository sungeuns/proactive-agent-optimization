"""Pair all outage phases on two transports to a single consenting recipient."""

import argparse
from collections import defaultdict
from pathlib import Path

from tools import offerwatch_catch as wire
from tools import offerwatch_catch_second as second

from . import catch as original
from . import catch_ceiling as prior
from . import catch_totals as retail
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-paths.json"
PLAN = ROOT / "research/catch-paths-plan.ko.md"
PLAN_SHA = "271e12f540e06e46b19be0add22049795156481a02335a406a603291ba9e608f"
PIN = "280780ce2cb3dd500ce35f9d48a4050bb4ac04895932f8b16ccb000d9af5a659"
# A control whose receipt is lost uses the same fan-out as always sending both.
ARMS = {
    "instant": ("instant", "single"),
    "bundle": ("bundle", "single"),
    "twice": ("twice", "single"),
    "parallel": ("bundle", "always"),
    "fallback": ("bundle", "missing"),
    "bare_fallback": ("instant", "missing"),
    "long_fallback": ("twice", "missing"),
    "same_route": ("bundle", "same"),
    "silent": ("bundle", "accepted"),
    "lost_receipts": ("bundle", "always"),
    "late": ("bundle", "stale"),
}
MODES = ("instant", "bundle", "twice")
SCOPES = prior.SCOPES


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return retail.sources() | {
        "parent": prior.PIN,
        "plan": PLAN_SHA,
        "analysis": digest(code.replace(token, b'PIN = ""')),
        "bound_code": digest(Path(prior.__file__).read_bytes()),
        "wire": digest(Path(wire.__file__).read_bytes()),
        "extended": digest(Path(second.__file__).read_bytes()),
        "changes": "Hypothetical attempts and private reviews. No network or screen observations.",
    }


def scenarios(size):
    links = prior.schedules(size)
    for width in (1, 2):
        period = 4 * width
        for a in range(period):
            for b in range(period):
                common = max(0, width - min(abs(a - b), period - abs(a - b)))
                yield (
                    f"{width}_{a}_{b}",
                    common,
                    links[f"loss{width}_{a}"],
                    links[f"loss{width}_{b}"],
                )


def index(shops, size):
    """Validate each public body. Join prices to budgets only on the receiving side."""
    traffic = {key: defaultdict(lambda: [0, 0, 0]) for key in MODES}
    events = {key: [] for key in MODES}
    targets = brief = eligible = 0
    for i, shop in enumerate(shops):
        need(shop and len(shop) <= wire.SKUS)
        rows = {key: defaultdict(list) for key in MODES}
        truth = {}
        for j, (cap, prices) in enumerate(shop):
            need(len(prices) == size)
            sku = f"P{j:05d}"
            sent = prior.publish(prices)
            for dest, source in zip(MODES, prior.ARMS, strict=True):
                for t, path in sent[source].items():
                    rows[dest][t].append([sku, path])
            for t, live in prior.episodes(prices, cap).items():
                truth[sku, t] = live
                targets += 1
                brief += len(live) == 1
        eligible += bool(truth)
        for mode in MODES:
            found = defaultdict(set)
            for t, items in rows[mode].items():
                if mode == "bundle" and t not in rows["instant"]:
                    continue
                version = second.VERSION if mode == "twice" and t >= 4 else wire.VERSION
                body = wire.encode([version, "Store", t, items])
                channel = traffic[mode][t]
                channel[0] += 1
                channel[1] += len(body)
                channel[2] += bool(truth)
                for sku, path in second.parse(body, "Store", t).items():
                    cap, p = shop[int(sku[1:])]
                    got = wire.crossing(path, t, cap, 1)
                    if got:
                        start, total = got
                        need(t in truth[sku, start] and total == p[t])
                        found[sku, start].add(t)
            exact(len(found), len(truth))
            for key, live in truth.items():
                start = key[1]
                receipts = found[key]
                need(start in receipts and receipts <= live)
                events[mode].append((i, start, len(live) == 1, receipts))
    return (
        traffic,
        events,
        {
            "eligible_shops": eligible,
            "target": targets,
            "one_observation": brief,
            "hourly": {
                "packets": len(shops) * (size - 1),
                "at_eligible_shops": eligible * (size - 1),
            },
        },
    )


def score(traffic, events, a, b, rule):
    primary = backups = retries = body = subset = duplicates = 0
    online = set(a)
    for t, (n, length, active) in traffic.items():
        primary += n
        retry = t not in a and rule == "same"
        backup = rule == "always" or (t not in a and rule in ("missing", "stale"))
        backups += n * backup
        retries += n * retry
        copies = 1 + backup + retry
        body += copies * length
        subset += copies * active
        if backup and t in b and rule != "stale":
            online.add(t)
            duplicates += n * (t in a)
    seen = set()
    valid = immediate = brief = 0
    for shop, start, short, slots in events:
        if not slots.isdisjoint(online):
            seen.add(shop)
            valid += 1
            immediate += start in online
            brief += short
    return {
        "primary": primary,
        "backups": backups,
        "retries": retries,
        "packets": primary + backups + retries,
        "bytes": body,
        "at_eligible_shops": subset,
        "duplicate_packets": duplicates,
        "valid": valid,
        "immediate": immediate,
        "one_observation": brief,
        "shops": len(seen),
    }


def gates(panel):
    return {
        scope: {
            method: {
                str(k): sum(
                    0 < r[method][scope] * k <= panel["hourly"][scope]
                    and 20 * r[method]["valid"] >= 19 * panel["target"] > 0
                    for r in panel["pairs"].values()
                )
                for k in (10, 100)
            }
            for method in ARMS
        }
        for scope in SCOPES
    }


def aggregate(shops, size=168):
    traffic, events, panel = index(shops, size)
    panel["pairs"] = {}
    for key, common, a, b in scenarios(size):
        row = {"common": common}
        for arm, (mode, rule) in ARMS.items():
            row[arm] = score(traffic[mode], events[mode], a, b, rule)
        panel["pairs"][key] = row
    panel["passed"] = gates(panel)
    return panel


def check(doc):
    exact(doc["sources"], sources())
    old = original.read()["panels"]
    later = prior.read()["panels"]
    exact(sorted(doc["panels"]), sorted(old))
    for year, panel in doc["panels"].items():
        first, last = old[year], later[year]
        exact(panel["meta"], first["meta"])
        for k in SCOPES:
            exact(panel["hourly"][k], first["fees"]["hourly"][k])
        need(0 <= panel["one_observation"] <= panel["target"])
        exact(panel["passed"], gates(panel))
        need(len(panel["pairs"]) == 80)
        for key, common, _, _ in scenarios(168):
            width, phase, _ = key.split("_")
            label = f"loss{width}_{phase}"
            row = panel["pairs"][key]
            exact(row["common"], common)
            for k in ("eligible_shops", "target"):
                exact(panel[k], first["results"][label][k])
            for mode in MODES:
                baseline = last if mode == "twice" else first
                for k in ("valid", "shops"):
                    exact(row[mode][k], baseline["results"][label][mode][k])
                for k in (*SCOPES, "bytes"):
                    exact(row[mode][k], baseline["fees"][mode][k])
            exact(row["silent"], row["bundle"])
            exact(row["parallel"], row["lost_receipts"])
            for k in ("valid", "shops", "immediate", "one_observation"):
                for name in ("late", "same_route"):
                    exact(row[name][k], row["bundle"][k])
                exact(row["parallel"][k], row["fallback"][k])
                need(row["bundle"][k] <= row["fallback"][k] <= row["long_fallback"][k])
                need(row["bare_fallback"][k] <= row["fallback"][k])
                if common == int(width):
                    exact(row["bundle"][k], row["fallback"][k])
            if not common:
                exact(row["fallback"]["immediate"], panel["target"])
            exact(row["fallback"]["immediate"], row["bare_fallback"]["valid"])
            for k in (*SCOPES, "bytes"):
                exact(row["parallel"][k], 2 * row["bundle"][k])
                for match in ("same_route", "late"):
                    exact(row[match][k], row["fallback"][k])
            for name, (mode, rule) in ARMS.items():
                result = row[name]
                need(
                    0
                    <= result["one_observation"]
                    <= min(panel["one_observation"], result["immediate"])
                )
                need(
                    0
                    <= result["shops"]
                    <= min(panel["eligible_shops"], result["valid"])
                )
                need(result["immediate"] <= result["valid"] <= panel["target"])
                n = row[mode]["packets"]
                exact(result["primary"], n)
                need(0 <= result["backups"] <= n and 0 <= result["retries"] <= n)
                if rule == "same":
                    exact(result["retries"], row["fallback"]["backups"])
                else:
                    exact(result["retries"], 0)
                if rule == "always":
                    exact(result["backups"], n)
                elif rule in ("single", "same", "accepted"):
                    exact(result["backups"], 0)
                elif name != "long_fallback":
                    exact(result["backups"], row["fallback"]["backups"])
                need(result["packets"] == n + result["backups"] + result["retries"])
                need(result["at_eligible_shops"] <= result["packets"])
                need(0 <= result["duplicate_packets"] <= result["backups"])
                if rule != "always":
                    need(result["duplicate_packets"] == 0)


def collect(panels=None):
    result = {"sources": sources(), "panels": {}}
    for y in retail.MEMBERS:
        meta, shops = panels[y] if panels is not None else retail.load(y)
        result["panels"][str(y)] = {"meta": meta, **aggregate(shops)}
    check(result)
    return result


def read():
    doc = prior._read(FILE, PIN)
    check(doc)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(collect(), doc)
    for year, panel in doc["panels"].items():
        print(year, panel["target"], panel["one_observation"], panel["passed"])
