"""Counterfactual shipping revisions, only equality of labels is observable."""

import argparse
import json
from collections import Counter
from pathlib import Path

from docs.downloads import offerwatch_rate as tool
from tools.sale_times import unique

from . import markup_market as market
from . import markup_paid as paid
from . import markup_shipping as woo
from .markup_market import need
from .patrol_history import ROOT, digest

PLAN = ROOT / "research/markup-versions-plan.ko.md"
OUT = ROOT / "results/markup-versions.json"
PAID_OUT = ROOT / "results/markup-versions-paid.json"
PINS = (
    "f917736562b5b070f9e10a2ad7c3a55456a9a373681cb0ebbd004910f58ed7f7",
    "66db8550f02645c7f13c92cda1b00468c218d0d5b6bd99d0fc462eddeeaae2a1",
)
RULES = (
    "retry",
    "unit_cache",
    "version_once",
    "version_retry",
    "version",
    "version_lag",
    "current",
    "churn",
)


def measure(history, cap):
    result = {k: tool.score(history, k, cap) for k in RULES if k != "churn"}
    # Fresh labels on every read leave only the unit screen. The independent
    # checkout total still determines success, regardless of the label.
    churn = [dict(r, shipping=i) for i, r in enumerate(history)]
    result["churn"] = tool.score(churn, "version", cap)
    return result


def prices(rows):
    return [{"unit": p, "shipping": s, "total": p + s} for p, s in rows]


def group_key(rows, cap):
    # Additional to affordability we need only the equality partition of
    # public labels and the repeated unit price for the negative cache.
    (_, a), (x, b), (y, c) = rows
    return (*market.pattern(rows, cap), a == b, a == c, b == c, x == y)


class GroupedPrices:
    """Retain decision counts only. No seller identifiers or raw histories."""

    def __init__(self):
        self.groups = Counter()
        self.examples = {}

    def add(self, rows):
        cap = sum(rows[0]) * 95 // 100
        key = group_key(rows, cap)
        if key not in self.examples:
            self.examples[key] = measure(prices(rows), cap)
        self.groups[key] += 1

    def summary(self):
        return combine((n, self.examples[k]) for k, n in self.groups.items())


def combine(entries):
    table = {k: Counter() for k in RULES}
    watches = 0
    for n, outcomes in entries:
        watches += n
        for key, r in outcomes.items():
            table[key].update({k: n * v for k, v in r.items()})
    return {"watches": watches, "policies": table}


def storefront():
    woo.report()
    entries = []
    for name in woo.RUNS:
        pages = woo.pages(json.loads(woo.measured(name).read_bytes())["pages"])
        for phases in woo.ROUNDS:
            for key in woo.KEYS:
                entries.append(
                    (1, measure([pages[phase, key] for phase in phases], woo.LIMIT))
                )
    return combine(entries)


def listings():
    groups = {i: GroupedPrices() for i in market.source.WINDOWS}

    def consume(panel, _sku, _seller, _first, initial, pair):
        if any(isinstance(x, str) for x in pair):
            return
        groups[panel].add((initial, *pair))

    market.scan(consume)
    return {str(i): data.summary() for i, data in groups.items()}


def metadata():
    return {
        "plan_sha256": digest(PLAN),
        "policy_sha256": digest(Path(tool.__file__)),
        "scope": "Simulated revision equality and cart selection. No observed revision or notification.",
    }


def purchases():
    rows, _ = paid.records()
    sample = GroupedPrices()
    for triple in paid.triples(rows, "state"):
        sample.add(tuple((r.price, r.cost) for r in triple))
    return sample.summary()


def rebuild():
    return (
        {
            **metadata(),
            "credit": market.source.CREDIT,
            "panels": {**listings(), "woo": storefront()},
        },
        {**metadata(), "credit": paid.CREDIT, "state": purchases()},
    )


def check_table(block, n, policies):
    table = block["policies"]
    need(block["watches"] == n and set(table) == set(RULES))
    for k in ("retry", "current"):
        need(
            all(
                table[k][field] == policies[k][field]
                for field in ("checks", "hits", "first_hit")
            )
        )
    eligible = table["retry"]["hits"]
    for name, r in table.items():
        need(set(r) == {"checks", "eligible", "hits", "first_hit"})
        need(all(type(c) is int for c in r.values()))
        need(0 <= r["first_hit"] <= r["hits"] <= r["eligible"] == eligible <= n)
        need(
            r["hits"]
            <= r["checks"]
            <= n * (1 if name in ("version_once", "current") else 2)
        )
    need(table["retry"] == table["churn"])
    for name in ("version_retry", "version", "current"):
        need(table[name]["hits"] == table[name]["first_hit"] == eligible)
    need(
        table["version_once"]["checks"]
        <= table["version"]["checks"]
        <= table["version_retry"]["checks"]
        <= table["retry"]["checks"]
    )


def audit(doc, other):
    need(doc == {**metadata(), "credit": market.source.CREDIT, "panels": doc["panels"]})
    need(other == {**metadata(), "credit": paid.CREDIT, "state": other["state"]})
    need(set(doc["panels"]) == {"1", "2", "woo"})
    need(doc["panels"]["woo"] == storefront())
    need(digest(market.OUT) == market.PIN and digest(paid.OUT) == paid.PIN)
    for name, source in market.validate(json.loads(market.OUT.read_bytes()))[
        "panels"
    ].items():
        panel = source["complete"]["5"]
        check_table(doc["panels"][name], panel["watches"], panel["policies"])
    state = json.loads(paid.OUT.read_bytes())["panels"]["state"]
    check_table(other["state"], state["triples"], state["policies"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    files = (OUT, PAID_OUT)
    need(tuple(map(digest, files)) == PINS)
    summaries = tuple(
        json.loads(f.read_bytes(), object_pairs_hook=unique) for f in files
    )
    audit(*summaries)
    if args.raw:
        need(rebuild() == summaries)
    print(
        "Checked shipping version simulation",
        "including raw histories" if args.raw else "and storefront controls",
    )


if __name__ == "__main__":
    main()
