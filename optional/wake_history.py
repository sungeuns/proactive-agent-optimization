"""Historical price replay with at most two additional public checks per subscription."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from decimal import Decimal

from tools.sale_times import require, unique

from . import carry_prices as carry

OUT = carry.OUT.with_name("wake-history.json")
PLAN = OUT.parents[1] / "research/wake-history-plan.ko.md"
PLAN_PIN = "c1706b6f88b4b71f0276729b4bb51acb888d09647f6462cf597c802ecfc37ff5"
PIN = "1e29175161aa8c25cff42dadd66e6c69c882c5ff13be418fce4e82bb6929df45"
EXTRA = {
    "2025-10": "261981d625594d4543b03d2c66ce7c58b914a33ef4def67e09aaad45099d9c05",
    "2026-06": "d4a527e4016a96f6bd14beaf63295fecca564aad8b836a42f15236fabee2511c",
    "2026-10": "a2b9e0ef33f9e70f4d237dbab04839cadb6addc0398d8cc20e2882e599c830e6",
}
SOURCES = {**carry.SOURCES, **EXTRA}
START = {"2026-06": 2, "2026-10": 10}
FEEDS = ("drops", "below", "once", "onceBelow")
CASES = ("now", "lost", "next", "both", "mix", "outage", "offline", "slotsOff")
MODES = ("direct", "stale", "timer", "reserve", "fill", "close")
FIELDS = ("first", "episode", "ever", "reads", "readRows")
POST = ("sent", "rows", "lost", "outside", "late", "replaced")
ALL = carry.ALL
SLOTS = carry.groups.bits([5, 10])
RESERVE = carry.groups.bits([10])
BLANK = carry.OUTAGE


def load(month):
    if month in carry.SOURCES:
        return carry.load(month)
    path = carry.base.panel.prior.SOURCES / f"pricecatcher_{month}.csv"
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == EXTRA[month])
    anchor = START.get(month, 1)
    data = {day: {} for day in (anchor, *range(15, 30))}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, strict=True)
        require(next(rows) == ["date", "premise_code", "item_code", "price"])
        for date, store, item, price in rows:
            day = int(date[8:])
            require(date[:7] == month and day >= anchor)
            if day not in data:
                continue
            key = int(store), int(item)
            if day != anchor and key not in data[anchor]:
                continue
            cents = Decimal(price) * 100
            require(key not in data[day] and cents == int(cents) > 0)
            data[day][key] = int(cents)
    require(data[anchor] and data[15])
    catalog = dict(enumerate(sorted(data[anchor]), 1))
    ids = {v: k for k, v in catalog.items()}
    return catalog, [{ids[k]: v for k, v in data[t].items()} for t in range(15, 30)]


def observe(initial, values):
    high = initial
    below = 0
    for bit, price in zip(carry.base.BITS, values, strict=True):
        if price is not None:
            if price < high:
                below |= bit
            high = max(high, price)
    return (*carry.observe(initial, values), below)


def publish(events):
    drops = [e[4] for e in events]
    days = carry.union(drops)
    first = [e[0] for e in events]
    start = carry.union(first)
    return {
        "drops": (days, drops),
        "below": (days, [e[5] & days for e in events]),
        "once": (start, first),
        "onceBelow": (start, [e[5] & start for e in events]),
    }


def latency(month, key, sent):
    s, i = key
    lag = 0
    for bit in carry.base.BITS:
        if bit & sent:
            d = 15 + bit.bit_length()
            digest = hashlib.sha256(
                f"wake/{month}/{s}/{i}/{d}".encode("ascii")
            ).digest()
            if digest[0] & 1:
                lag |= bit
    return lag


def transit(sent, loss, lag):
    ok = sent & ~loss
    fresh = ok & ~lag
    old = (ok & lag) << 1
    # One current publication supersedes any earlier packet arriving with it.
    return (
        fresh,
        old & ALL & ~fresh,
        (sent & loss).bit_count(),
        old >> 14,
        (old & fresh).bit_count(),
    )


def reads(low, fresh, stale, timer, close=0):
    """Use prior observations only. Low/fresh/stale are per-item day masks."""
    pending = 0
    still = ALL
    clues = []
    for seen, hint in zip(fresh, stale, strict=True):
        if seen:
            earliest = seen & -seen
            hint &= earliest - 1
            still &= -earliest
        else:
            still = 0
        clues.append(hint)
        pending |= hint

    def next_after(bit, candidates):
        if not bit:
            return 0
        # A full read resolves this item's later stale hints only if it is low today.
        rem = 0
        for prices, seen in zip(low, fresh, strict=True):
            if not prices & bit:
                if not seen:
                    return candidates
                rem |= (seen & -seen) - 1
        return candidates & rem

    timer &= ~still
    first = timer & -timer
    fixed = first | next_after(first, timer ^ first)
    # The 10th day is separate from the first useful late hint.
    hold = timer & RESERVE
    if hold and not pending & (hold - 1):
        later = 0
        for prices, hint in zip(low, clues, strict=True):
            if not prices & hold:
                later |= hint & ~hold
        reserve = hold | (later & -later)
    else:
        first = pending & -pending
        reserve = first | next_after(first, hold)

    def reactive(options):
        u = options | pending
        first = u & -u
        if not first:
            return 0
        todo = next_after(first, options)
        for prices, hint in zip(low, clues, strict=True):
            if not prices & first:
                todo |= hint
        todo &= ~first
        return first | (todo & -todo)

    return 0, reactive(0), fixed, reserve, reactive(timer), reactive(close & ~still)


def score(row, events, fresh, plan):
    row[3] += plan.bit_count()
    for e, seen in zip(events, fresh, strict=True):
        mask = plan | seen
        row[0] += bool(e[0] & mask)
        row[1] += bool(e[1] & mask)
        row[2] += bool(e[2] & mask)
        row[4] += (e[3] & plan).bit_count()


def summarize(n, raw, best, sent=0):
    s = dict(zip(FIELDS, raw, strict=True))
    s["sameCostMilli"] = carry.mixed(n, sent + s["reads"], best)
    return s


def profile():
    return ([0] * len(POST), [[0] * len(FIELDS) for _ in MODES], Counter())


def measure(month, catalog, days):
    n = 0
    histories = Counter()
    table = {c: {f: profile() for f in FEEDS} for c in CASES}
    fixed = {c: [0] * len(FIELDS) for c in ("online", "offline", "slotsOff")}
    for batch in carry.groups.assign(month, catalog, days[0]):
        n += 1
        events = [
            observe(days[0][key], [d.get(key) for d in days[1:]]) for key, _ in batch
        ]
        low = [e[2] for e in events]
        histories.update(low)
        feeds = publish(events)
        largest = feeds["drops"][0]
        key = catalog[batch[0][0]]
        losses = carry.prior.losses(month, key, 15, largest)
        mixed = latency(month, key, largest)
        blank = [0] * len(low)
        for k, off in (("online", 0), ("offline", BLANK), ("slotsOff", SLOTS)):
            plan = reads(low, blank, blank, SLOTS & ~off)[2]
            score(fixed[k], events, blank, plan)
        for case, missing, lag in (
            ("now", 0, 0),
            ("lost", losses, 0),
            ("next", 0, ALL),
            ("both", losses, ALL),
            ("mix", losses, mixed),
            ("outage", BLANK, 0),
            ("offline", BLANK, 0),
            ("slotsOff", SLOTS, 0),
        ):
            off = {"offline": BLANK, "slotsOff": SLOTS}.get(case, 0)
            for feed, (sent, rows) in feeds.items():
                a, b, l, out, replaced = transit(sent, missing, lag)
                post, scores, weights = table[case][feed]
                post[0] += sent.bit_count()
                post[1] += sum(r.bit_count() for r in rows)
                post[2] += l
                post[3] += out
                post[4] += b.bit_count()
                post[5] += replaced
                fresh = []
                stale = []
                for e, p in zip(events, rows, strict=True):
                    eligible = p & e[2]
                    fresh.append(eligible & a)
                    stale.append((eligible << 1) & b)
                    if e[1] and not fresh[-1] & e[1]:
                        weights[e[1] & ~off] += 1
                plans = reads(
                    low, fresh, stale, SLOTS & ~(off | a), (1 << 13) & ~(off | a)
                )
                for row, plan in zip(scores, plans, strict=True):
                    score(row, events, fresh, plan)
    eligible = 5 * n - histories[0]
    best = carry.best_common(histories)
    without = Counter()
    for mask, count in histories.items():
        without[carry.base.first_run(mask) & ~BLANK] += count
    best_off = optima(without)
    no_slots = Counter()
    for mask, count in histories.items():
        no_slots[carry.base.first_run(mask) & ~SLOTS] += count
    best_no_slots = optima(no_slots)
    alternatives = {"offline": best_off, "slotsOff": best_no_slots}
    blocks = {}
    for case, methods in table.items():
        blocks[case] = {}
        ref = alternatives.get(case, best)
        for feed, (post, scores, weights) in methods.items():
            x = dict(zip(POST, post, strict=True))
            x["bestExtra2"] = scores[0][1] + optima(weights)["2"]
            x["policy"] = {
                k: summarize(n, row, ref, x["sent"])
                for k, row in zip(MODES, scores, strict=True)
            }
            blocks[case][feed] = x
    return {
        "groups": n,
        "eligible": eligible,
        "registered": n * 5,
        "oneDay": sum(
            c
            for mask, c in histories.items()
            if carry.base.first_run(mask).bit_count() == 1
        ),
        "fixed": {
            k: summarize(n, v, alternatives.get(k, best)) for k, v in fixed.items()
        },
        "best": best,
        "bestOffline": best_off,
        "bestSlotsOff": best_no_slots,
        "cases": blocks,
    }


def optima(weights):
    # An offline day blocks reads but does not split a real uninterrupted price run.
    best = [0] * 15
    for mask, score in enumerate(carry.base.coverage(weights)):
        n = mask.bit_count()
        best[n] = max(best[n], score)
    return {str(i): v for i, v in enumerate(best)}


def build():
    months = {}
    for month in SOURCES:
        catalog, days = load(month)
        months[month] = measure(month, catalog, days)
        print(month, months[month]["groups"], months[month]["eligible"], flush=True)
        del catalog, days
    return {
        "sources": SOURCES,
        "plan": PLAN_PIN,
        "prior": carry.PIN,
        "months": months,
        "old": carry.base.totals({k: months[k] for k in carry.SOURCES}),
        "new": carry.base.totals({k: months[k] for k in EXTRA}),
        "all": carry.base.totals(months),
    }


def verify(data):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN == data["plan"])
    raw = carry.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == carry.PIN == data["prior"])
    refs = json.loads(raw)["months"]
    months = data["months"]
    require(data["sources"] == SOURCES and set(months) == set(SOURCES))
    for name, keys in (("old", carry.SOURCES), ("new", EXTRA), ("all", SOURCES)):
        require(data[name] == carry.base.totals({m: months[m] for m in keys}))
    for m, cohort in months.items():
        n = cohort["groups"]
        count = cohort["eligible"]
        require(0 < cohort["oneDay"] <= count <= cohort["registered"] == 5 * n)
        require(cohort["best"]["14"] == count)
        require(set(cohort["cases"]) == set(CASES))
        for key in ("best", "bestOffline", "bestSlotsOff"):
            a = cohort[key]
            require(a["0"] == 0 and a["14"] <= count)
            require(all(a[str(i)] <= a[str(i + 1)] for i in range(14)))
        if m in refs:
            require(
                all(
                    cohort[k] == refs[m][k]
                    for k in ("groups", "eligible", "registered", "oneDay", "best")
                )
            )
        for case, feeds in cohort["cases"].items():
            ref = cohort[
                {"offline": "bestOffline", "slotsOff": "bestSlotsOff"}.get(case, "best")
            ]
            require(set(feeds) == set(FEEDS))
            for key, x in feeds.items():
                require(set(x) == set(POST) | {"bestExtra2", "policy"})
                require(
                    0
                    <= x["lost"] + x["outside"] + x["late"] + x["replaced"]
                    <= x["sent"]
                    <= 14 * n
                )
                require(x["sent"] <= x["rows"] <= 5 * x["sent"])
                policy = x["policy"]
                require(set(policy) == set(MODES))
                require(policy["direct"]["reads"] == 0)
                require(policy["stale"]["reads"] <= x["late"])
                require(policy["timer"]["episode"] <= x["bestExtra2"] <= count)
                for r in policy.values():
                    require(set(r) == set(FIELDS) | {"sameCostMilli"})
                    require(0 <= r["first"] <= r["episode"] <= r["ever"] <= count)
                    require(0 <= r["readRows"] <= 5 * r["reads"] <= n * 10)
                    require(
                        r["sameCostMilli"]
                        == carry.mixed(n, x["sent"] + r["reads"], ref)
                    )
                    require(policy["direct"]["episode"] <= r["episode"])
                    if case == "now":
                        require(r["first"] == count)
                if case in ("next", "both"):
                    require(
                        policy["direct"]["ever"] == 0 and x["bestExtra2"] == ref["2"]
                    )
                    require(
                        all(
                            policy["timer"][k] == cohort["fixed"]["online"][k]
                            for k in FIELDS
                        )
                    )
                if case == "slotsOff":
                    require(policy["timer"] == policy["direct"])
                if m in refs and case in carry.SCENARIOS and key != "onceBelow":
                    name = {"drops": "rows", "below": "group", "once": "once"}[key]
                    check = refs[m]["scores"][case][name]
                    require(all(x[k] == check[k] for k in ("sent", "lost", "outside")))
                    require(
                        all(policy["stale"][k] == check[k] for k in policy["stale"])
                    )
                    require(x["rows"] <= check["rows"])
            require(feeds["once"]["rows"] == count)
            require(feeds["drops"]["rows"] <= feeds["below"]["rows"])
            require(count <= feeds["onceBelow"]["rows"] <= feeds["below"]["rows"])
            require(
                feeds["once"]["sent"]
                == feeds["onceBelow"]["sent"]
                <= feeds["drops"]["sent"]
                == feeds["below"]["sent"]
            )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    f = p.add_mutually_exclusive_group()
    f.add_argument("--record", action="store_true")
    f.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.record:
        OUT.write_text(json.dumps(verify(build()), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(build() == data)
    print("Wake history", digest, data["all"]["eligible"])


if __name__ == "__main__":
    main()
