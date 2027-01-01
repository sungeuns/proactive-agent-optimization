"""Counterfactual delivery cuts after the first verified Stow guest quote."""

import json
from collections import Counter

from tools.sale_times import require, unique

from . import stow_screen as lab
from .fold import digest

PLAN = lab.PLAN.with_name("stow-receipt-plan.ko.md")
OUT = lab.OUT.parent.parent / "stow-receipt.json"
PIN = "521184f41349c5a1401b3b5715bb889af0c63a181e8f1c717fef2eae8b3e4464"
POLICIES = ("server", "client", "local")
CUTS = ("none", "response", "receipt")


def trace(path, policy, cut):
    """One grant. Only count hypothetical candidates for a separately authorized later quote."""
    require(policy in POLICIES and cut in CUTS)
    result = Counter(
        sent=0,
        quotes=0,
        shown=0,
        acks=0,
        accepted=0,
        closed=0,
        quiet=0,
        blocked=0,
        next_candidate=0,
    )
    used = displayed = closed = False
    for total, issued in path:
        if not issued or closed:
            continue
        result["sent"] += 1
        if total > 10000:
            continue
        if displayed:
            result["quiet"] += 1
        elif used:
            result["blocked"] += 1
            result["next_candidate"] = 1
        else:
            used = True
            result["quotes"] += 1
            if policy == "server":
                closed = True
            if cut == "response":
                continue
            displayed = True
            result["shown"] += 1
            if policy == "client":
                result["acks"] += 1
                if cut != "receipt":
                    result["accepted"] += 1
                    closed = True
    result["closed"] = int(closed)
    return result


def paths(shop):
    initial = lab.amounts(shop["initial"]["seller"])
    require(set(initial) == set(lab.KEYS))
    histories = {sku: [] for sku in lab.KEYS}
    checked = set()
    for case in shop["cases"]:
        amounts = lab.amounts(case["seller"][2])
        require(set(amounts) == set(histories))
        items = case["request"]["issued"]
        sent = dict(items)
        require(len(items) == len(sent) and set(sent) <= set(histories))
        newly = set()
        for sku, path in histories.items():
            amount = amounts[sku]
            publish = (
                amount < initial[sku] and sum(prev <= amount for prev, _ in path) < 2
            )
            require((sku in sent) == publish)
            if publish:
                require(sent[sku] == amount)
            if amount <= 10000 and sku not in checked:
                require(publish)
                newly.add(sku)
            path.append((amount, publish))
        expected = {k: amounts[k] for k in newly}
        checks = case["checks"].get("fresh", [0, 0, []])[2]
        require(len(checks) == len(newly) and lab.amounts(checks) == expected)
        for r in checks:
            require(
                [item[:2] for item in r["calls"]] == [["cart", 200], ["batch", 207]]
            )
        visible = [
            (key[6:], text)
            for key, text, a, b, _ in case["screen"]["runs"]
            if key.startswith("fresh.") and 0 <= a <= b - 500 and b < lab.DURATION
        ]
        require(
            len(visible) == len(newly)
            and dict(visible) == {k: f"{v:,}원" for k, v in expected.items()}
        )
        checked.update(newly)
    require(checked == set(histories))
    return histories


def analyze(shop):
    histories = paths(shop)
    counts = Counter()
    for path in histories.values():
        eligible = [i for i, (price, _) in enumerate(path) if price <= 10000]
        require(all(path[i][1] for i in eligible[:2]))
        if len(eligible) > 1:
            counts[str(eligible[1] - eligible[0])] += 1
    outcomes = {}
    for cut in CUTS:
        outcomes[cut] = {}
        for policy in POLICIES:
            stats = Counter()
            for path in histories.values():
                stats.update(trace(path, policy, cut))
            outcomes[cut][policy] = dict(stats)
    return {
        "items": len(histories),
        "later": sum(counts.values()),
        "gap": dict(counts),
        "outcomes": outcomes,
    }


def build():
    shops = lab.load()["shops"]
    return {
        "plan": digest(PLAN),
        "screen": digest(lab.OUT),
        "shops": {name: analyze(shop) for name, shop in zip("AB", shops, strict=True)},
    }


def totals(data):
    out = {}
    for cut in CUTS:
        out[cut] = {}
        for policy in POLICIES:
            stats = Counter()
            for record in data["shops"].values():
                stats.update(record["outcomes"][cut][policy])
            out[cut][policy] = dict(stats)
    return out


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    require(data == build())
    return data


if __name__ == "__main__":
    for cut, row in totals(load()).items():
        print(cut, row)
