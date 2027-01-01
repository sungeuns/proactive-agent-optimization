"""Measure antecedent cart coverage without releasing personal, session or product keys."""

import argparse
import csv
import gzip
import json
import sys
from collections import Counter, defaultdict, deque
from datetime import date
from hashlib import file_digest, sha256
from pathlib import Path

from . import catch_renew_dropwave_demand as source

ROOT = source.ROOT
PLAN = ROOT / "research/catch-renew-cartlink-history-plan.ko.md"
PLAN_PIN = "e79dafed89bd04604b9e4ad64e56c2821f26c3717fbf56cbb7430ed1a6cb859b"
SCOPE_PLAN = PLAN.with_name("catch-renew-cartlink-history-scope.ko.md")
SCOPE_PLAN_PIN = "2a21ba39bd7ef0bcd37af8c2dd47a068388cad1f3da8dd18df4587521c72c619"
CAPS = (1, 2, 3, 5, 10, 20)
OUT = ROOT / "results/catch-renew-cartlink-history.json"
DAY = 86400
WEEK = DAY * 7
HOUR = 3600
KINDS = ("view", "cart", "remove_from_cart", "purchase")


def need(ok):
    if not ok:
        raise ValueError("cart history input or counts differ")


def timeline(folder, name, counts):
    """Group simultaneous records regardless of order. Never retain session IDs."""
    start, end = source.DATES[name]
    origin = date.fromisoformat(start)
    previous = last_day = ""
    now = offset = 0
    batch = []
    for file, pin in source.FILES[name].items():
        path = folder / file
        with path.open("rb") as stream:
            need(file_digest(stream, "sha256").hexdigest() == pin)
        n = 0
        with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
            rows = csv.reader(stream)
            need(next(rows) == source.HEADER.split(","))
            for ts, kind, key, _, _, _, value, account, _ in rows:
                n += 1
                day = ts[:10]
                if not start <= day <= end:
                    continue
                if ts != previous:
                    need(ts > previous and ts.endswith(" UTC"))
                    if batch:
                        yield now, batch
                    previous, batch = ts, []
                    if day != last_day:
                        offset = (date.fromisoformat(day) - origin).days * DAY
                        last_day = day
                    now = (
                        offset
                        + int(ts[11:13]) * 3600
                        + int(ts[14:16]) * 60
                        + int(ts[17:19])
                    )
                batch.append((kind, int(key), int(account), source.cents(value)))
        counts[file] = n
        print(file, n, file=sys.stderr, flush=True)
    if batch:
        yield now, batch


def period(d):
    return "hour" if d <= HOUR else "day" if d <= DAY else "week"


def width(others):
    return next((str(cap) for cap in CAPS if others < cap), "above20")


def profile(row, age, others, adds, match, each=False):
    row["events"] += 1
    row["age." + period(age)] += 1
    if match:
        row["threshold"] += 1
        if each:
            need(adds == 1)
            row["each." + period(age) + "." + width(others)] += 1
        key = "once" if adds == 1 else "many"
        row["scope." + key + "." + period(age) + "." + width(others)] += 1
        if not others:
            row["singleton"] += 1
            if adds == 1:
                row["oneAdd"] += 1
    if not others:
        row["singleAnyPrice"] += 1
        if adds == 1:
            row["singleOneAddAnyPrice"] += 1


def analyze(name, stream, end):
    cohort = source.cohort(name)
    result = {
        label: {"cart": Counter(), "view": Counter(), "return": defaultdict(Counter)}
        for label in (
            ("november", "other") if name == "cosmetics" else ("electronics",)
        )
    }
    audit = Counter()
    cart = defaultdict(dict)
    watching = defaultdict(dict)
    active = Counter()
    repeats = Counter()
    previous = {}
    expiry = deque()
    pending = defaultdict(list)
    pending_expiry = deque()

    def discard(sku, user):
        previous_cart = cart[sku].pop(user, None)
        if previous_cart is not None:
            if previous_cart[2] > 1:
                repeats[user] -= 1
                if repeats[user] == 0:
                    del repeats[user]
            active[user] -= 1
            if not active[user]:
                del active[user]

    last = -1
    for now, rows in stream:
        need(last < now < end)
        last = now
        while expiry and expiry[0][0] <= now - WEEK:
            t, sku, user, added = expiry.popleft()
            if added:
                old = cart[sku].get(user)
                if old and old[0] == t:
                    discard(sku, user)
            elif watching[sku].get(user, (None,))[0] == t:
                del watching[sku][user]
        while pending_expiry and pending_expiry[0][0] < now - DAY:
            t, k = pending_expiry.popleft()
            if k in pending and pending[k][0][0] == t:
                pending[k].pop(0)
                if not pending[k]:
                    del pending[k]
        group = result[cohort(now)]
        cart_counts, view_counts = group["cart"], group["view"]
        attempts, prices, personal, closing = {}, {}, {}, set()
        returning = {}
        for kind, sku, user, price in rows:
            audit[kind] += 1
            pair = sku, user
            if pair in pending:
                returning.setdefault(pair, set()).add(kind)
            if kind == "view":
                if prices.setdefault(sku, price) != price:
                    prices[sku] = 0
                if personal.setdefault(pair, price) != price:
                    personal[pair] = 0
            else:
                if kind != "cart":
                    need(kind in ("remove_from_cart", "purchase"))
                    closing.add(pair)
                    price = 0
                p, n = attempts.get(pair, (price, 0))
                attempts[pair] = (price if p == price else 0, n + 1)
        for pair, actions in returning.items():
            for started, report in pending.pop(pair):
                report[
                    "next." + (next(iter(actions)) if len(actions) == 1 else "multiple")
                ] += 1
                report["nextIn." + period(now - started)] += 1
        for (sku, user), (price, n) in attempts.items():
            old = cart[sku].get(user)
            if price:
                if old is None:
                    active[user] += 1
                if (old and old[2] == 1) or (not old and n > 1):
                    repeats[user] += 1
                cart[sku][user] = (now, price, n + (old[2] if old else 0), False)
                expiry.append((now, sku, user, True))
                audit["registrations"] += 1
            else:
                discard(sku, user)
                watching[sku].pop(user, None)
        for sku, price in prices.items():
            t, old = previous.get(sku, (-DAY - 1, 0))
            previous[sku] = (now, price)
            if not (0 < price < old and now - t <= DAY):
                continue
            if now >= WEEK:
                audit["drops"] += 1
            for user, (start, base, adds, hit) in cart[sku].items():
                if hit or start >= now or not old * 100 > 95 * base >= price * 100:
                    continue
                cart[sku][user] = (start, base, adds, True)
                if now < WEEK:
                    audit["cartWarmup"] += 1
                    continue
                profile(
                    cart_counts,
                    now - start,
                    active[user] - 1,
                    adds,
                    True,
                    not repeats[user],
                )
                if (sku, user) in personal:
                    cart_counts["sameSecondView"] += 1
            for user, (start, base) in list(watching[sku].items()):
                if not old * 100 > 95 * base >= price * 100:
                    continue
                del watching[sku][user]
                if now < WEEK:
                    audit["viewWarmup"] += 1
                    continue
                pair = sku, user
                if pair in personal:
                    view_counts["sameSecondView"] += 1
                    continue
                view_counts["events"] += 1
                view_counts["age." + period(now - start)] += 1
                basket = cart[sku].get(user)
                stratum = "noCart"
                if basket and basket[0] < now:
                    start2, base2, adds, _ = basket
                    others = active[user] - 1
                    match = old * 100 > base2 * 95 >= price * 100
                    profile(
                        group.setdefault("intersection", Counter()),
                        now - start2,
                        others,
                        adds,
                        match,
                        not repeats[user],
                    )
                    stratum = (
                        "otherCart"
                        if not match
                        else "many"
                        if others
                        else "repeat"
                        if adds != 1
                        else "one"
                    )
                    view_counts["priorCart"] += 1
                elif basket:
                    view_counts["sameSecondCart"] += 1
                    stratum = "sameSecondCart"
                report = group["return"][stratum]
                report["events"] += 1
                if now + DAY >= end:
                    report["censored"] += 1
                else:
                    pending[pair].append((now, report))
                    pending_expiry.append((now, pair))
        for (sku, user), base in personal.items():
            if not base or (sku, user) in closing:
                watching[sku].pop(user, None)
            else:
                watching[sku][user] = (now, base)
                expiry.append((now, sku, user, False))
                audit["viewStarts"] += 1
    need(
        all(
            k in KINDS
            or k in ("viewStarts", "registrations", "cartWarmup", "viewWarmup", "drops")
            for k in audit
        )
    )
    return {"audit": audit, "cohorts": result}


def generate(folder):
    doc = {
        "credit": source.CREDIT,
        "plan": PLAN_PIN,
        "inputs": source.FILES,
        "files": {},
        "markets": {},
    }
    for name, dates in source.DATES.items():
        a, b = map(date.fromisoformat, dates)
        doc["markets"][name] = analyze(
            name, timeline(folder, name, doc["files"]), ((b - a).days + 1) * DAY
        )
    return doc


EACH_PLAN = PLAN.with_name("catch-renew-cartlink-history-each.ko.md")
EACH_PLAN_PIN = "decca82e2c8f665b9c99ae2919bc0f6db50018ed0ff681069f4f3873842eab9f"
EACH = OUT.with_name("catch-renew-cartlink-history-each.json")
SCOPE = OUT.with_name("catch-renew-cartlink-history-scope.json")
PIN = "cecf3147bd30c13e77b9f76180306081a7b9d0bb15bd1e1f0b6f053e293a781d"
SCOPE_PIN = "ebea70f72171a9b8236e413df9664923376e49552148f806b947994e0d4d3292"
AGES = ("hour", "day", "week")
BUCKETS = (*map(str, CAPS), "above20")


EACH_PIN = "49c4b7be5dc7127384aa1f48d2f25fb0de6a27c865671c896da7be81428a1ba4"


def separate(report, *, each=False):
    data = (
        {"plan": EACH_PLAN_PIN, "scope": SCOPE_PIN, "tables": {}}
        if each
        else {"plan": SCOPE_PLAN_PIN, "first": PIN, "tables": {}}
    )
    prefix = "each." if each else "scope."
    for v in report["markets"].values():
        for g, w in v["cohorts"].items():
            tab = data["tables"][g] = {}
            for key in ("cart", "intersection"):
                row = w.get(key, {})
                tab[key] = {k: row.pop(k) for k in list(row) if k.startswith(prefix)}
    return data


def volume(tab, limit=None, *, once=False, age="week"):
    need(limit in CAPS or limit is None)
    need(age in AGES)
    keys = BUCKETS if limit is None else BUCKETS[: CAPS.index(limit) + 1]
    return sum(
        tab.get(f"scope.{u}.{a}.{b}", 0)
        for u in (("once",) if once else ("once", "many"))
        for a in AGES[: AGES.index(age) + 1]
        for b in keys
    )


def each_volume(tab, limit=None, age="week"):
    need(limit in CAPS or limit is None)
    need(age in AGES)
    keys = BUCKETS if limit is None else BUCKETS[: CAPS.index(limit) + 1]
    return sum(
        tab.get(f"each.{a}.{b}", 0) for a in AGES[: AGES.index(age) + 1] for b in keys
    )


def verify_each(tables, each):
    need(set(each) == set(tables) == {"cart", "intersection"})
    for k, tab in each.items():
        need(sum(tab.values()) == each_volume(tab))
        for a in AGES:
            for b in BUCKETS:
                value = tab.get(f"each.{a}.{b}", 0)
                target = tables[k].get(f"scope.once.{a}.{b}", 0)
                need(type(value) is int and 0 <= value <= target)
                if b == "1":
                    need(value == target)


def verify_counts(group, tables):
    view = Counter(group["view"])
    cart = Counter(group["cart"])
    inside = Counter(group.get("intersection", {}))
    ret = group["return"]
    need(set(ret) <= {"noCart", "sameSecondCart", "otherCart", "many", "repeat", "one"})

    def n(kind):
        return ret.get(kind, {}).get("events", 0)

    for row in (view, cart, inside, *ret.values(), *tables.values()):
        need(all(type(v) is int and v >= 0 for v in row.values()))
    for row in (view, cart, inside):
        need(row["events"] == sum(row["age." + a] for a in AGES))
    need(view["events"] == sum(x["events"] for x in ret.values()))
    need(view["sameSecondCart"] == n("sameSecondCart"))
    need(
        view["priorCart"]
        == inside["events"]
        == view["events"] - n("noCart") - n("sameSecondCart")
    )
    need(inside["threshold"] == n("one") + n("many") + n("repeat"))
    need(inside["singleton"] == n("one") + n("repeat"))
    need(inside["oneAdd"] == n("one"))
    need(cart["events"] == cart["threshold"])
    for row in ret.values():
        visits = sum(v for k, v in row.items() if k.startswith("next."))
        need(visits == row.get("nextIn.hour", 0) + row.get("nextIn.day", 0))
        need(visits + row.get("censored", 0) <= row["events"])
    for key, row in (("cart", cart), ("intersection", inside)):
        tab = tables[key]
        need(volume(tab) == sum(tab.values()) == row["threshold"])
        need(volume(tab, 1) == row["singleton"])
        need(volume(tab, 1, once=True) == row["oneAdd"])
        need(
            row["oneAdd"]
            <= row["singleOneAddAnyPrice"]
            <= row["singleAnyPrice"]
            <= row["events"]
        )
        need(row["singleton"] <= row["singleAnyPrice"])
        for age in AGES:
            need(
                sum(v for k, v in tab.items() if "." + age + "." in k)
                <= row["age." + age]
            )


def load(path, pin):
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == pin)
    return json.loads(raw)


def check():
    from . import catch_renew_firstlook_demand as prior

    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    need(sha256(SCOPE_PLAN.read_bytes()).hexdigest() == SCOPE_PLAN_PIN)
    data = load(OUT, PIN)
    scope = load(SCOPE, SCOPE_PIN)
    each = load(EACH, EACH_PIN)
    need(sha256(EACH_PLAN.read_bytes()).hexdigest() == EACH_PLAN_PIN)
    need(each["plan"] == EACH_PLAN_PIN and each["scope"] == SCOPE_PIN)
    need(scope["first"] == PIN and scope["plan"] == SCOPE_PLAN_PIN)
    need(data["plan"] == PLAN_PIN and data["credit"] == source.CREDIT)
    need(data["inputs"] == source.FILES and data["files"] == source.frozen()["audit"])
    old = prior.frozen()
    for name, v in data["markets"].items():
        a = Counter(v["audit"])
        outside = sum(data["files"][f] for f in source.FILES[name]) - sum(
            a[k] for k in KINDS
        )
        need(outside == (0 if name == "cosmetics" else 2265))
        if name == "cosmetics":
            for k in ("drops", "registrations"):
                need(a[k] == old["audit"][k])
            need(a["cartWarmup"] == old["audit"]["warmup"])
        else:
            need(name == "electronics" and a["drops"] == 0)
        for label, counters in v["cohorts"].items():
            verify_counts(counters, scope["tables"][label])
            verify_each(scope["tables"][label], each["tables"][label])
            if name == "cosmetics":
                need(
                    counters["cart"]["events"] == old["groups"][label]["opportunities"]
                )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="REES46_DIR")
    folder = p.parse_args().raw
    doc = check()
    scope = load(SCOPE, SCOPE_PIN)
    each = load(EACH, EACH_PIN)
    if folder:
        regenerated = generate(folder)
        need(separate(regenerated, each=True) == each)
        need(separate(regenerated) == scope)
        need(regenerated == doc)
    groups = doc["markets"]["cosmetics"]["cohorts"]
    views = sum((Counter(g["view"]) for g in groups.values()), Counter())
    cart = sum((Counter(g["intersection"]) for g in groups.values()), Counter())
    print(
        "Observed view crossings, antecedent carts, common price threshold, one item, one add"
    )
    print(
        views["events"],
        cart["events"],
        cart["threshold"],
        cart["singleton"],
        cart["oneAdd"],
    )
    tab = sum((Counter(scope["tables"][k]["intersection"]) for k in groups), Counter())
    print("Maximum distinct products", (*CAPS, "any"))
    print("Single add", [volume(tab, n, once=True) for n in (*CAPS, None)])
    for name in ("intersection", "cart"):
        narrowed = sum((Counter(each["tables"][k][name]) for k in groups), Counter())
        print(
            name,
            "all products added once",
            [each_volume(narrowed, n) for n in (*CAPS, None)],
        )


if __name__ == "__main__":
    main()
