"""Check past-selected fallback timers on later simultaneous mobile uploads."""

import argparse
import csv
import io
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from tools import offerwatch_catch_budget as timer

from . import catch_network as network
from .catch_ceiling import _read
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-budget.json"
PLAN = ROOT / "research/catch-budget-plan.ko.md"
PLAN_SHA = "4e255bdaf65f563058ba4ffabb404e6d125f052a4eb56a04ce35c5969448b341"
PIN = "73d2545d69b6bbcb9757e3b64a4d72d5bd764c7499dbb3babb86b1a6ceb77363"
STABILITY = ROOT / "research/catch-stability-plan.ko.md"
STABILITY_SHA = "790b242b0881f85af916c2a6fbe444217987738ea856a798ab0a7997bcde42a2"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    need(digest(STABILITY.read_bytes()) == STABILITY_SHA)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return network.sources() | {
        "plan": PLAN_SHA,
        "stability": STABILITY_SHA,
        "parent": network.PIN,
        "analysis": digest(code.replace(token, b'PIN = ""')),
        "timers": digest(Path(timer.__file__).read_bytes()),
        "changes": "Selected timers on 2017. Evaluated 2018 under constant-duration delay model. Checked group deletions.",
    }


def table(rows):
    results = {}
    for protocol, _, point in network.triples(rows):
        for d in network.DEADLINES:
            hist = results.setdefault((protocol, str(d)), Counter())
            hist[network.bins(point, d)] += 1
    return results


def groups(rows, field):
    buckets = defaultdict(list)
    for r in rows:
        if r["protocol"] == "HTTPS":
            key = (
                r[field] if field == "bus" else datetime.fromisoformat(r[field]).date()
            )
            need(key)
            buckets[key].append(r)
    return sorted(
        [dict(table(chunk)["HTTPS", "1000"]) for chunk in buckets.values()],
        key=lambda x: sorted(x.items()),
    )


def sensitivity(panel, blocks):
    controls = panel["report"]["policies"]
    routes = [
        [j for j, t in enumerate(controls[f"parallel_{k}"]["start_quarters"]) if t == 0]
        for k in (1, 2)
    ]
    whole = Counter(panel["test"])

    def measure(hist):
        def lost(route):
            return sum(n for s, n in hist.items() if all(s[j] == "5" for j in route))

        all_down = hist.get("555", 0)
        single, dual = map(lost, routes)
        best = min(lost([j]) for j in range(3))
        return {
            "n": sum(hist.values()),
            "single": single,
            "dual": dual,
            "three": all_down,
            "best_single_after": best,
            "tenfold": [x > 0 and x >= 10 * all_down for x in (single, dual, best)],
        }

    result = {"all": measure(whole)}
    for field, parts in blocks.items():
        together = Counter()
        inside, without = [], []
        for part in parts:
            need(part and all(type(n) is int and n > 0 for n in part.values()))
            together.update(part)
            inside.append(measure(part))
            kept = whole - Counter(part)
            if kept:
                without.append(measure(kept))
        exact(dict(together), dict(whole))
        result[field] = {"inside": inside, "without": without}
    return result


def collect():
    data = network.RAW.read_bytes()
    need(digest(data) == network.RAW_SHA)
    parts = {2017: [], 2018: []}
    for row in csv.DictReader(io.StringIO(data.decode("ascii"))):
        when = datetime.fromisoformat(row["Timestamp"])
        need((when.year, when.month) in ((2017, 12), (2018, 1), (2018, 2)))
        parts[when.year].append(row)
    early, late = map(table, parts.values())
    doc = {"sources": sources(), "panels": {}}
    for p, d in sorted(early):
        a, b = early[p, d], late[p, d]
        doc["panels"][f"{p}_{d}"] = {
            "train": dict(a),
            "test": dict(b),
            "report": timer.assess(a, b),
        }
    doc["blocks"] = {f: groups(parts[2018], f) for f in ("Timestamp", "bus")}
    doc["stability"] = sensitivity(doc["panels"]["HTTPS_1000"], doc["blocks"])
    check(doc)
    return doc


def check(doc):
    exact(doc["sources"], sources())
    base = network.read()["panels"]
    need(len(doc["panels"]) == 6)
    exact(sorted(doc["blocks"]), ["Timestamp", "bus"])
    exact(doc["stability"], sensitivity(doc["panels"]["HTTPS_1000"], doc["blocks"]))
    for p, old in base.items():
        for d in network.DEADLINES:
            data = doc["panels"][f"{p}_{d}"]
            a, b = map(Counter, (data["train"], data["test"]))
            exact(dict(a + b), old[str(d)]["all"]["bins"])
            report = data["report"]
            exact(report, timer.assess(a, b))
            controls = report["policies"]
            exact(controls["parallel_3"]["test_misses"], report["common_misses"])
            for k in range(1, 4):
                entry = controls[f"parallel_{k}"]
                for period in ("train", "test"):
                    exact(entry[period + "_attempts"], k * report[period])
            for c in timer.CAPS:
                control = controls[f"limit_{c}"]
                need(10 * control["train_attempts"] <= report["train"] * c)


def read():
    doc = _read(FILE, PIN)
    check(doc)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(collect(), doc)
    for key, data in doc["panels"].items():
        report = data["report"]
        print(
            key,
            report["train"],
            report["test"],
            report["common_misses"],
            report["policies"]["limit_20"],
        )
