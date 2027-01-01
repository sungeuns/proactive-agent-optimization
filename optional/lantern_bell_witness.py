"""Offline public price revisions. A candidate is only a request for a new cart check."""

import gzip
import hashlib
import json
from collections import Counter

from . import lantern_bell_gap as gap
from .lantern_bell_gap import agent

OUT = gap.OUT.with_name("lantern-bell-witness.json")
PIN = "3a9d9cd08d9b407248bd48031a94a11cf8c76d1deb7fea5d956a49eb15c53b70"
MODES = ("current", "prior", "carry", "two")
SHOP = "demo"


def check(ok):
    if not ok:
        raise ValueError("Missing or inconsistent current seller evidence")


def encode(obj):
    return json.dumps(
        obj, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()


def pair_ok(p):
    return (
        type(p) is list
        and len(p) == 2
        and agent.number(p[0])
        and agent.number(p[1], 0)
        and agent.number(sum(p))
    )


def rows_ok(items):
    check(type(items) is dict and len(items) <= 100)
    check(all(agent.valid(k) and pair_ok(v) for k, v in items.items()))


def parse(raw, shop, expected):
    check(
        type(raw) is bytes
        and 0 < len(raw) <= 49152
        and agent.valid(shop)
        and agent.number(expected)
    )
    try:
        msg = json.loads(raw.decode("ascii"), object_pairs_hook=agent.cart.unique)
    except RecursionError as e:
        raise ValueError("Excessive nesting") from e
    check(type(msg) is dict and msg.keys() == {"v", "shop", "rev", "items", "prior"})
    check(type(msg["v"]) is int and msg["v"] == 1 and msg["shop"] == shop)
    check(agent.number(msg["rev"]) and msg["rev"] == expected)
    items = msg["items"]
    rows_ok(items)
    prior = msg["prior"]
    check(type(prior) is dict and prior.keys() <= items.keys())
    for k, entries in prior.items():
        check(type(entries) is list and 1 <= len(entries) <= 2)
        before = 0
        last = None
        for entry in entries:
            check(type(entry) is list and len(entry) == 3)
            n = entry[0]
            check(agent.number(n) and before < n < expected and pair_ok(entry[1:]))
            check(last != entry[1:])
            before, last = n, entry[1:]
        check(last != items[k])
    check(encode(msg) == raw)
    return msg


class Publisher:
    """Publish all public SKUs. No account preferences or thresholds are used."""

    def __init__(self, shop, mode):
        check(agent.valid(shop) and mode in MODES)
        self.shop = shop
        self.mode = mode
        self.rev = 0
        self.items = {}
        self.prior = {}

    def publish(self, rev, items):
        check(agent.number(rev) and rev == self.rev + 1)
        rows_ok(items)
        prior = {}
        for k, pair in items.items():
            if self.mode == "current" or k not in self.items:
                continue
            entries = self.prior.get(k, []) if self.mode in ("carry", "two") else []
            if pair != self.items[k]:
                entries = entries + [[self.rev, *self.items[k]]]
            if entries:
                prior[k] = entries[-2:] if self.mode == "two" else entries[-1:]
        body = encode(
            {"v": 1, "shop": self.shop, "rev": rev, "items": items, "prior": prior}
        )
        msg = parse(body, self.shop, rev)
        self.rev = rev
        self.items = msg["items"]
        self.prior = msg["prior"]
        return body


class Watch:
    """One private subscription. Host authenticates the current seller and revision."""

    def __init__(self, shop, budgets):
        check(agent.valid(shop) and type(budgets) is dict and 1 <= len(budgets) <= 100)
        check(all(agent.valid(k) and agent.number(v) for k, v in budgets.items()))
        self.shop = shop
        self.budgets = dict(budgets)
        self.rev = 0
        self.items = {}

    @property
    def unknown(self):
        return sorted(self.budgets.keys() - self.items.keys())

    def withdraw(self, sku):
        check(agent.valid(sku) and sku in self.budgets)
        del self.budgets[sku]

    def poll(self, current, tag, expected, lookup):
        """A revalidated current view plus a second public read only on ambiguity."""
        check(agent.number(expected) and expected > self.rev)
        items = agent.parse(current, tag)
        ambiguous = (
            self.rev
            and expected > self.rev + 1
            and any(
                sku in items
                and sku in self.items
                and sum(items[sku]) <= budget
                and sum(self.items[sku]) <= budget
                for sku, budget in self.budgets.items()
            )
        )
        if ambiguous:
            raw = lookup()
            check(parse(raw, self.shop, expected)["items"] == items)
        else:
            raw = encode(
                {
                    "v": 1,
                    "shop": self.shop,
                    "rev": expected,
                    "items": items,
                    "prior": {},
                }
            )
        return self.observe(raw, expected)

    def observe(self, raw, expected):
        doc = parse(raw, self.shop, expected)
        check(expected > self.rev)
        candidates = []
        items = doc["items"]
        for k in sorted(self.budgets):
            if k not in items or k not in self.items:
                continue
            budget = self.budgets[k]
            old = self.items[k]
            entries = doc["prior"].get(k, [])
            # When the stored observation falls inside the supplied run of
            # consecutive changes, those changes must agree with it.
            if entries and entries[0][0] <= self.rev:
                known = next((e[1:] for e in entries if e[0] >= self.rev), items[k])
                check(known == old)
            # A previous price is relevant only inside the unobserved interval.
            left = sum(old) > budget or any(
                self.rev < n < expected and a + b > budget for n, a, b in entries
            )
            if sum(items[k]) <= budget and left:
                candidates.append(k)
        self.rev = expected
        self.items = items
        return candidates


def counterexamples():
    out = {}
    for name, values in {
        "unchanged_tail": [8, 15, 8, 8],
        "deeper_cut": [8, 15, 9, 8],
        "longer": [8, 15, 10, 9, 8],
        "unknown": [8, 15, None, 8],
        "expired": [15, 8, 15],
    }.items():
        result = {}
        for mode in MODES:
            writer = Publisher(SHOP, mode)
            consumer = Watch(SHOP, {"A": 10})
            for rev, v in enumerate(values, 1):
                raw = writer.publish(rev, {"A": [v, 0]} if v else {})
                if rev in (1, len(values)):
                    result[mode] = consumer.observe(raw, rev)
        out[name] = {"units": values, "candidates": result}
    return out


def sizes(bodies):
    return [
        (len(body), len(gzip.compress(body, compresslevel=6, mtime=0)))
        for body in bodies
    ]


def replay():
    reference = gap.verify()
    samples = gap.source()
    public = [agent.parse(raw, agent.etag(raw)) for raw, _, _ in samples]
    emitted = {"legacy": [raw for raw, _, _ in samples]}
    for mode in MODES:
        seller = Publisher(SHOP, mode)
        emitted[mode] = [seller.publish(n, items) for n, items in enumerate(public, 1)]
    costs = {k: sizes(seq) for k, seq in emitted.items()}
    summary = {}
    traces = []
    for (label, online), original in zip(
        gap.schedules(len(samples) - 1), reference["sqlite"], strict=True
    ):
        kind, length, offset = label
        check(original[:3] == [kind, length, offset])
        records = {}
        for mode, messages in (emitted | {"on_demand": emitted["legacy"]}).items():
            consumer = Watch(SHOP, dict.fromkeys(public[0], 100000))
            picks = []
            prior = None
            total = Counter()
            key = "legacy" if mode == "on_demand" else mode
            for tick in [-1, *online]:
                n = tick + 1
                raw = messages[n]
                if raw == prior:
                    total["not_modified"] += 1
                else:
                    total["plain"] += costs[key][n][0]
                    total["gzip"] += costs[key][n][1]
                prior = raw
                total["requests"] += 1
                if mode == "legacy":
                    continue
                if mode == "on_demand":

                    def lookup(index=n, target=total):
                        target["requests"] += 1
                        target["extra"] += 1
                        target["plain"] += costs["two"][index][0]
                        target["gzip"] += costs["two"][index][1]
                        return emitted["two"][index]

                    tasks = consumer.poll(raw, agent.etag(raw), n + 1, lookup)
                else:
                    tasks = consumer.observe(raw, n + 1)
                if tick < 0:
                    check(not tasks)
                    consumer.withdraw("LOC04")
                if tasks:
                    _, sku, cart = samples[n]
                    check(tasks == [sku])
                    quote = agent.cart.receipt(cart)
                    check(quote["sku"] == sku and quote["total"] == 100000)
                    check(consumer.items[sku] == [quote["unit"], quote["shipping"]])
                    picks.append(tick)
            if mode == "legacy":
                check(total["not_modified"] == original[4])
                picks = original[3]
            else:
                check(
                    total["not_modified"] == (original[4] if mode == "on_demand" else 0)
                )
                if mode == "current":
                    check(picks == original[3])
                else:
                    expected = [
                        t
                        for j, t in zip([-1] + online, online)
                        if gap.step(reference["timeline"], j, t)["hits1"]
                    ]
                    check(picks == expected)
            total["candidates"] = len(picks)
            total["opportunities"] = reference["events"]
            total["trials"] = 1
            records[mode] = picks
            for name in (kind, kind + "-" + str(length), "all"):
                group = summary.setdefault(name, {})
                group.setdefault(mode, Counter()).update(total)
        traces.append([*label, records["current"], records["prior"]])
    return {
        "source": gap.SOURCE_PIN,
        "sqlite_reference": gap.PIN,
        "counterexamples": counterexamples(),
        "totals": summary,
        "windows": traces,
        "sizes": costs,
        "public": {
            k: hashlib.sha256(gap.encode([b.decode() for b in rows])).hexdigest()
            for k, rows in emitted.items()
        },
    }


def verify():
    check(gap.digest(OUT) == PIN)
    result = replay()
    check(gap.encode(result) == OUT.read_bytes())
    return result


if __name__ == "__main__":
    data = verify()
    for key in ("period-1", "period-3", "outage", "period", "all"):
        print(
            key,
            {
                mode: (v["candidates"], v["gzip"])
                for mode, v in data["totals"][key].items()
            },
        )
