"""Offline bound on extra on-time reviews after one or two missed publications."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from tools.sale_times import unique

from . import catch_totals as retail
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-ceiling.json"
PARENT = FILE.with_name("catch.json")
PARENT_SHA = "a6c7f7cd9e66c54b7e37a24626ce9b74dbd3c7aded8a60dcbd4766b1d632e148"
PLAN = ROOT / "research/catch-ceiling-plan.ko.md"
PLAN_SHA = "50ac8e68a8e366f367cf2ea484f41a7afad9ca96dfbd5827e2f7ba0777844abb"
PIN = "f0780d3d4a12e872fb4a856eb3c59efb7a29eac96d01ba7672e85ee9b6201535"
ARMS = ("instant", "repeat", "twice")
METHODS = (*ARMS, "matched_four")
SCOPES = ("packets", "at_eligible_shops")


def _read(path, pin):
    raw = path.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == pin and canonical(doc) == raw)
    return doc


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    parent = _read(PARENT, PARENT_SHA)
    provenance = retail.sources()
    for key, value in provenance.items():
        exact(parent["sources"][key], value)
    # The result pin is the only self-reference in the script.
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return provenance | {
        "comparison": PARENT_SHA,
        "plan": PLAN_SHA,
        "analysis": digest(code.replace(token, b'PIN = ""')),
        "changes": "Aggregated hypothetical seller packets and online review ceilings only.",
    }


def schedules(size):
    scenarios = {"online": set(range(2, size))}
    for width in (1, 2):
        period = 4 * width
        for first in range(period):
            blocked = {(first + j) % period for j in range(width)}
            scenarios[f"loss{width}_{first}"] = {
                t for t in range(2, size) if t % period not in blocked
            }
    return scenarios


def episodes(prices, cap):
    """Enumerate every eligible interval independently of seller signals."""
    active = {}
    for start in range(2, len(prices)):
        if prices[start - 1] <= cap or not 0 < prices[start] <= cap:
            continue
        stop = start + 1
        while stop < len(prices) and 0 < prices[stop] <= cap:
            stop += 1
        active[start] = set(range(start, stop))
    return active


def publish(prices):
    """Extend each observed drop forward. First retained start gives longest row."""
    sent = {name: {} for name in ARMS}
    for t in range(2, len(prices)):
        before = prices[t - 1]
        for now in range(t, min(t + 3, len(prices))):
            if not 0 < prices[now] < before:
                break
            for method in ARMS[now - t :]:
                sent[method].setdefault(now, prices[t - 1 : now + 1])
    return sent


def candidates(sent, cap):
    """Keep all receipt times proving each still-live crossing, for later de-dup."""
    found = defaultdict(set)
    for now, path in sent.items():
        if not 0 < path[-1] <= cap:
            continue
        for offset, price in enumerate(reversed(path[:-1])):
            if not price:
                break
            if price > cap:
                found[now - offset].add(now)
                break
    return found


def evenly(prices, n):
    """One hypothetical snapshot at each right endpoint with history since consent."""
    slots = len(prices) - 2
    need(0 <= n <= slots)
    ends = [1 + (slots * k) // n for k in range(1, n + 1)]
    return {t: prices[max(1, t - 3) : t + 1] for t in ends}


def trace(prices, cap, event_rows, n):
    ideal = episodes(prices, cap)
    methods = {k: candidates(v, cap) for k, v in event_rows.items()}
    methods["matched_four"] = candidates(evenly(prices, n), cap)
    for name, found in methods.items():
        need(found.keys() <= ideal.keys())
        for start, receipts in found.items():
            need(receipts <= ideal[start])
        if name in ARMS:
            extra = ARMS.index(name)
            need(
                dict(found)
                == {
                    start: live & set(range(start, start + extra + 1))
                    for start, live in ideal.items()
                }
            )
    return methods | {"ceiling": ideal}


def _packet_bytes(t, rows):
    # Exact compact JSON with anonymized labels. The fourth price is an
    # analytical extension and is not accepted by the published Catch-1 reader.
    return len(
        json.dumps(
            ["OfferWatch-Catch-1", "Store", t, rows], separators=(",", ":")
        ).encode("ascii")
    )


def _target(fees, key, count, rows, eligible):
    fees[key]["packets"] += count
    fees[key]["rows"] += rows
    if eligible:
        fees[key]["at_eligible_shops"] += count


def _shop(rows, fees, results, online, size):
    need(rows and all(len(p) == size for _, p in rows))
    public = [publish(prices) for _, prices in rows]
    messages = {key: defaultdict(list) for key in ARMS}
    for item, sent in enumerate(public):
        for key in ARMS:
            for t, path in sent[key].items():
                messages[key][t].append([f"P{item:05d}", path])
    n = len(messages["twice"])
    watches = [
        trace(prices, cap, sent, n)
        for (cap, prices), sent in zip(rows, public, strict=True)
    ]
    active = [methods for methods in watches if methods["ceiling"]]
    _target(fees, "hourly", size - 1, len(rows) * (size - 1), active)
    _target(fees, "matched_four", n, len(rows) * n, active)
    for key, channel in messages.items():
        _target(fees, key, len(channel), sum(map(len, channel.values())), active)
        fees[key]["publishing_shops"] += bool(channel)
        fees[key]["bytes"] += sum(
            _packet_bytes(t, packet) for t, packet in channel.items()
        )
    if not active:
        return
    target = sum(len(paths["ceiling"]) for paths in active)
    for label, slots in online.items():
        counts = results[label]
        counts["eligible_shops"] += 1
        counts["target"] += target
        for key in (*METHODS, "ceiling"):
            reviews = sum(
                not times.isdisjoint(slots)
                for paths in active
                for times in paths[key].values()
            )
            counts[key]["valid"] += reviews
            counts[key]["shops"] += int(reviews > 0)


def gates(fees, result):
    """A reduction in packet count has value only at the preregistered coverage."""
    return {
        scope: {
            method: [
                k
                for k in (10, 100)
                if result["target"] > 0
                and 20 * result[method]["valid"] >= 19 * result["target"]
                and 0 < k * fees[method][scope] <= fees["hourly"][scope]
            ]
            for method in METHODS
        }
        for scope in SCOPES
    }


def aggregate(shops, size=168):
    online = schedules(size)
    fees = {key: dict.fromkeys((*SCOPES, "rows"), 0) for key in (*METHODS, "hourly")}
    for key in ARMS:
        fees[key].update(bytes=0, publishing_shops=0)
    results = {
        label: {"target": 0, "eligible_shops": 0}
        | {method: {"valid": 0, "shops": 0} for method in (*METHODS, "ceiling")}
        for label in online
    }
    for rows in shops:
        _shop(rows, fees, results, online, size)
    for counts in results.values():
        counts["passed"] = gates(fees, counts)
    return {"fees": fees, "results": results}


def check(doc):
    exact(doc["sources"], sources())
    base = _read(PARENT, PARENT_SHA)["panels"]
    exact(sorted(doc["panels"]), sorted(base))
    for year, panel in doc["panels"].items():
        parent = base[year]
        exact(panel["meta"], parent["meta"])
        fees = panel["fees"]
        for key in ("hourly", "instant", "repeat"):
            exact(fees[key], parent["fees"][key])
        for scope in SCOPES:
            need(
                fees["repeat"][scope]
                <= fees["twice"][scope]
                == fees["matched_four"][scope]
                <= fees["hourly"][scope]
            )
        for field in ("bytes", "rows"):
            need(fees["repeat"][field] <= fees["twice"][field])
        exact(fees["repeat"]["publishing_shops"], fees["twice"]["publishing_shops"])
        exact(sorted(panel["results"]), sorted(schedules(168)))
        for label, row in panel["results"].items():
            before = parent["results"][label]
            for key in ("target", "eligible_shops"):
                exact(row[key], before[key])
            for key in ("instant", "repeat"):
                exact(row[key] | {"unsupported": 0}, before[key])
            exact(row["passed"], gates(fees, row))
            exact(row["twice"], row["ceiling"])
            if not label.startswith("loss2_"):
                exact(row["repeat"], row["twice"])
            for field, limit in (("shops", "eligible_shops"), ("valid", "target")):
                need(row["repeat"][field] <= row["twice"][field] <= row[limit])
                need(0 <= row["matched_four"][field] <= row["ceiling"][field])


def collect(panels=None):
    origin = sources()
    results = {}
    for year in retail.MEMBERS:
        meta, shops = panels[year] if panels is not None else retail.load(year)
        results[str(year)] = {"meta": meta, **aggregate(shops)}
        del shops
    doc = {"sources": origin, "panels": results}
    check(doc)
    return doc


def read():
    doc = _read(FILE, PIN)
    check(doc)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    result = read()
    if args.replay:
        exact(collect(), result)
    for year, data in result["panels"].items():
        print(year, data["fees"])
        for name, row in data["results"].items():
            print(
                name, row["target"], {k: row[k]["valid"] for k in (*METHODS, "ceiling")}
            )
