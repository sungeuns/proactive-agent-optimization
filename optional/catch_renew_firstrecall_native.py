"""Replay each temporary grant, shipping response and WooCommerce draft hold."""

import json
from collections import Counter
from hashlib import sha256
from statistics import median

from . import catch_renew_firstgrant_native as prior
from . import catch_renew_firstrecall_native_live as live
from . import catch_renew_firstrecall_native_order_live as orders

need, same, integer = live.need, prior.same, prior.integer
OUT = live.ROOT / "results/catch-renew-firstrecall-native.json"
RAW = OUT.parent / "measured" / OUT.name
ORDER = RAW.with_name("catch-renew-firstrecall-native-order.json")
PIN = "c2211a30927ae28bcf015a233c005ef77a896efbd5330242759f9feebb96a1c9"
ORDER_PIN = "8ed4ce1ee34fa7228749db0e863442744cf0603c20ae84a73bbf1b2f779f4abf"
LIMITS = [20000, 4, 4]
FAIL = "woocommerce_product_not_enough_stock"
STOCK_ERROR = "woocommerce_rest_product_partially_out_of_stock"


def setup(store, zone):
    same(
        store["version"],
        {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "php": "8.5.4",
            "database": "11.8.6",
            "timezone": zone,
            "db_schema": "11.4.1",
        },
    )
    same(store["engines"], ["InnoDB"] * 3)
    same(store["setup"], [True])
    same(store["orders"], [0])
    a, b = store["seed"]["ids"]
    need(integer(a, 1) < integer(b, 1))


class Replay:
    """Maintain separate models of raw stock, draft holds and the non-reserving grants."""

    def __init__(self, row, cid, case, prior_us):
        name, mode, external = case
        same([row["cid"], row["case"], row["mode"]], [cid, name, mode])
        self.key = cid * 10
        self.mode = mode
        self.name = name
        self.grants = []
        self.lines = [[1, 1]] * 4 + external
        self.rows = []
        self.t = 1000 * prior.ledger(row["init"], LIMITS, {}, prior_us // 1000)
        ttl = 4000 if name == "expire" else 10000
        same(row["raised"], [5000, 110001])
        need(len(row["prime"]) == 4)
        for i, c in enumerate(row["prime"]):
            prior.cart(c, self.key + i, prime=True)
            need(c[1] >= self.t // 1000000)
        need(len(row["requests"]) == 4)
        for i, r in enumerate(row["requests"]):
            start, *_, end = prior.request(r, self.key + i)
            need(
                start >= self.t and start // 1000000 >= max(c[2] for c in row["prime"])
            )
            same(
                [r["barrier"], r["decision"], r["taken"], r["filled"]],
                [None, "granted", i, i],
            )
            same([r["snapshot"], r["limits"]], [LIMITS, LIMITS])
            grant = prior.receipt(r, ttl)
            same(grant["n"], (cid - 1) * 4 + 1 + i)
            self.grants.append(
                [grant["n"], grant["issued_ms"], grant["until_ms"], 0, 0]
            )
            self.t = end
        same(self.cards(row["shown"])[0], list(range(4)))
        self.rows = [[0, 0] for _ in self.lines]
        same(row["open"], [len(self.lines)] * 2)
        need(("blocker" in row) == bool(external))
        if external:
            need(self.hold(row["blocker"], 4))

    def tick(self, x):
        self.t = integer(x, self.t)
        return x

    def held(self):
        return [sum(d[i] for d in self.rows) for i in range(2)]

    def state(self, state):
        begin = self.tick(state["begin"])
        end = self.tick(state["end"])
        same(
            state,
            {
                "begin": begin,
                "end": end,
                "stock": LIMITS,
                "held": self.held(),
                "rows": self.rows,
                "grants": self.grants,
                "orders": [len(self.rows)] * 2,
            },
        )
        need(max(self.held()) <= 4)

    def cards(self, views):
        need(len(views) == 4)
        sold = max(self.held()) == 4
        usable = []
        free = []
        end = self.t
        for i, v in enumerate(views):
            at = integer(v["at_ms"], self.t // 1000)
            n, start, stop, revoked, paused = self.grants[i]
            present = not revoked and not paused
            applied = present and start <= at < stop
            c = v["cart"]
            need(len(c) == 8 and len(c[6]) == 5)
            need(self.t // 1000000 <= c[1] <= c[2] <= at // 1000)
            same(c[6][-1], [STOCK_ERROR] if sold else [])
            checked = c[:6] + [c[6][:-1] + [[]], c[7]]
            prior.cart(checked, self.key + i, 0 if applied else 5000)
            fields = (
                {"n": n, "issued_ms": start, "until_ms": stop, "revoked": 0}
                if present
                else {"issued_ms": 0, "until_ms": 0}
            )
            same(
                v,
                fields
                | {
                    "ok": applied and not sold,
                    "saved": 5000 if applied else 0,
                    "cart": c,
                    "at_ms": at,
                },
            )
            if applied:
                free.append(i)
            if applied and not sold:
                usable.append(i)
            end = max(end, at * 1000)
        self.tick(end)
        return usable, free

    def hold(self, attempt, k, mid=None):
        self.tick(attempt["start"])
        row = self.lines[k]
        same([attempt["k"], attempt["request"]], [k, row])
        same(self.rows[k], [0, 0])
        current = self.held()
        visited = []
        ok = True
        for i, qty in enumerate(row):
            if not qty:
                continue
            visited.append(i)
            if qty + current[i] > 4:
                ok = False
                break
        for i, call in zip(visited, attempt["calls"], strict=True):
            same(call[0], i)
            self.tick(call[1])
        if mid is None:
            same([attempt["paused"], attempt["resume"]], [0, 0])
        else:
            need(k == 5 and not ok and visited == [0, 1])
            self.tick(attempt["paused"])
            self.rows[k] = [row[0], 0]
            mid()
            self.tick(attempt["resume"])
        self.tick(attempt["end"])
        same(attempt["result"], "ok" if ok else FAIL)
        self.rows[k] = row if ok else [0, 0]
        return ok

    def confirm(self, r, winners):
        self.tick(r["start"])
        self.tick(r["end"])
        need(self.t // 1000 < min(g[2] for g in self.grants))
        same(r["confirmed"], sorted(winners))

    def probe(self, r, order=None):
        supplied = order is not None
        same("order" in r, supplied)
        if supplied:
            same(r["order"], list(order))
            self.confirm(r["before"], [])
        else:
            order = range(4)
        winners = []
        for k, attempt in zip(order, r["attempts"], strict=True):
            if self.hold(attempt, k):
                winners.append(k)
        self.state(r["state"])
        if supplied:
            self.confirm(r["checked"], winners)
        self.rows[:4] = [[0, 0]] * 4
        self.state(r["released"])
        if supplied:
            self.confirm(r["after"], [])
        return set(winners)

    def phase(self, record, probe=True, expired=False):
        r = record["refresh"]
        self.tick(r["start"])
        active = [g for g in self.grants if not g[3] and g[1] <= self.t // 1000 < g[2]]
        if expired:
            need(max(g[2] for g in self.grants) <= self.t // 1000)
        else:
            need(min(g[2] for g in self.grants) > self.t // 1000)
        cap = 4 - max(self.held())
        same(
            [r["mode"], r["limits"], r["held"], r["active"], r["cap"]],
            [self.mode, LIMITS, self.held(), [g[0] for g in active], cap],
        )
        if self.mode != "fixed":
            for pos, g in enumerate(active):
                g[3 if self.mode == "drop" else 4] = int(pos >= cap)
        self.tick(r["end"])
        self.state(r["state"])
        usable, free = self.cards(record["views"])
        same("probe" in record, probe)
        if probe:
            winners = self.probe(record["probe"])
            same(sorted(winners), list(range(cap)))
        else:
            winners = set()
        if not expired:
            need(self.t // 1000 < min(g[2] for g in self.grants))
        return set(usable), set(free), winners

    def close(self, row):
        self.rows = []
        self.state(row["close"])

    def replay(self, row):
        active, free, winners = self.phase(row["first"])
        stats = Counter(
            waves=1,
            carts=4,
            free=len(free),
            cartValid=len(active),
            reserved=len(winners),
            validWithHold=len(active & winners),
            validMiss=len(active - winners),
            freeMiss=len(free - winners),
        )
        for field, kind in [
            ("withdrawn", "withdraw"),
            ("mid", "partial"),
            ("stalled", "partial"),
            ("rollback", "partial"),
            ("next", "later"),
            ("unseen", "later"),
            ("checked", "later"),
        ]:
            same(field in row, self.name == kind)
        if self.name == "withdraw":
            self.grants[2][3] = 1
            self.state(row["withdrawn"])
        if self.name == "partial":

            def stalled():
                stats["during"] = len(self.phase(row["mid"], probe=False)[0])

            need(not self.hold(row["stalled"], 5, stalled))
            stats["afterRollback"] = len(self.phase(row["rollback"])[0])
        if self.name == "later":
            need(self.hold(row["next"], 5))
            self.state(row["unseen"]["state"])
            new = self.probe(row["unseen"]["probe"])
            stats["lateMiss"] = len(active - new)
            stats["afterNext"] = len(self.phase(row["checked"])[0])
        self.rows = [[0, 0]] * len(self.lines)
        self.state(row["release"])
        after, _, restored = self.phase(row["after"], expired=self.name == "expire")
        stats.update(
            restoredValid=len(after),
            restoredWithHold=len(after & restored),
            resumed=len(after - active),
        )
        self.close(row)
        return stats


def summarize(data):
    same(data["sources"], live.sources())
    groups = {m: Counter() for m in live.MODES}
    by_case = {}
    for store, zone in zip(data["stores"], live.base.ZONES, strict=True):
        setup(store, zone)
        t = 0
        for i, (row, case) in enumerate(
            zip(store["waves"], live.schedule(zone), strict=True), 1
        ):
            run = Replay(row, i, case, t)
            stats = run.replay(row)
            t = run.t
            need(t // 1000000 < store["seed"]["end"])
            name, mode, _ = case
            if name in live.CASES:
                groups[mode].update(stats)
            by_case.setdefault(name, {}).setdefault(mode, Counter()).update(stats)
    return {"total": groups, "byCase": by_case, "remainingOrdersAtClose": 0}


def permutations(data):
    same(data["sources"], orders.sources())
    total = Counter()
    cases = {}
    delays = []
    for store, zone in zip(data["stores"], live.base.ZONES, strict=True):
        setup(store, zone)
        names, arrivals = orders.plans(zone)
        need(len(set(arrivals)) == len(arrivals) == 24)
        t = 0
        for i, (row, name) in enumerate(zip(store["waves"], names, strict=True), 1):
            run = Replay(row, i, (name, "pause", live.CASES[name]), t)
            visible = run.phase(row["first"], probe=False)[0]
            for r, order in zip(row["runs"], arrivals, strict=True):
                winners = run.probe(r, order)
                need(len(visible) == len(winners))
                delays.append(r["checked"]["end"] - r["checked"]["start"])
                stats = Counter(
                    rounds=1,
                    attempts=4,
                    supported=len(visible),
                    reserved=len(winners),
                    matched=len(visible & winners),
                    noHold=len(visible - winners),
                    heldButPaused=len(winners - visible),
                    exact=int(visible == winners),
                    confirmed=len(r["checked"]["confirmed"]),
                    leftAfterRelease=len(r["after"]["confirmed"]),
                )
                total.update(stats)
                cases.setdefault(name, Counter()).update(stats)
            run.close(row)
            t = run.t
            need(t // 1000000 < store["seed"]["end"])
    return {
        "total": total,
        "byCase": cases,
        "remainingOrdersAtClose": 0,
        "confirmationUs": {
            "n": len(delays),
            "min": min(delays),
            "median": median(delays),
            "max": max(delays),
        },
    }


def frozen(order=False):
    raw = (ORDER if order else RAW).read_bytes()
    need(sha256(raw).hexdigest() == (ORDER_PIN if order else PIN))
    return json.loads(raw)


def check():
    result = summarize(frozen()) | {"permutations": permutations(frozen(True))}
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    data = check()
    print(json.dumps({"first": data["total"], "orders": data["permutations"]["total"]}))
