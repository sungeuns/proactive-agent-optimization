"""Prove the fixed-week limit, then test causal spillover on daily observations."""

import argparse
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from . import catch_renew_doorbell_price as earlier

src = earlier.source
PLAN = src.ROOT / "research/catch-renew-bank-limit-plan.ko.md"
PLAN_HASH = "870c97956256cd0b474743ba22716697f85657a558bf5fd1ec3bb255e3069d6e"
RESULT = src.ROOT / "results/measured/catch-renew-bank-limit.json"
PULSE_PLAN = src.ROOT / "research/catch-renew-bank-limit-pulse-plan.ko.md"
PULSE_HASH = "1f4abb3ce9ab9ca1d0c1b8457323bc0aab5f0ae564e4c37b3e8ef5caa44ff0f5"
PIN = "1b8c134e12b032ec5652e715c650eb0f6d098f555fb38defe4be603e6a5b1716"
METHODS = ("pair", "pending", "limited", "pulse", "daily")
MISSES = ("tail_only", "one_week", "added", "contended")


def need(ok):
    if not ok:
        raise ValueError("inconsistent weekly bound")


def route(prices):
    """Day, observed value, pre-drop value or zero, and two public flags."""
    previous = high = 0
    last_drop = last_possible = -7
    active = follow = False
    for day, now in enumerate(prices):
        if now <= 0:
            continue
        drop = now < previous
        if now >= high:
            high, last_drop, active = now, -7, False
            follow = False
        elif drop:
            if day - last_drop <= 6:
                active = True
            if day - last_possible <= 6:
                follow = True
            last_drop = day
        if drop or follow:
            last_possible = day
        yield day, now, previous if drop else 0, drop or active, drop or follow
        previous = now


def decisions(records, prices, cap, method, lag):
    """Only a paid check may inspect prices[today]. The feed is ordered."""
    need(method in METHODS and lag in (0, 1))
    paid = []
    checked = -1
    pending = False
    for day, value, previous, limited, pulse in records:
        if not previous and not (
            method == "daily"
            or (method == "limited" and limited)
            or (method == "pulse" and pulse)
        ):
            continue
        arrival = day + lag
        if arrival >= len(prices):
            break
        week = arrival // 7
        # Close older blocks without a trigger. This also handles empty weeks.
        while len(paid) < week:
            t = len(paid) * 7 + 6
            paid.append(t)
            if prices[t] > 0:
                checked, pending = t, False
        cross = previous > cap >= value
        if cross and day > checked:
            pending = True
        trigger = cross if method == "pair" else pending and value <= cap
        if len(paid) == week and trigger:
            paid.append(arrival)
            if prices[arrival] > 0:
                checked, pending = arrival, False
    paid.extend(range(len(paid) * 7 + 6, len(prices), 7))
    return paid


def links(truth, end, count):
    """Each positive flag identifies a single distinct episode, including tail-only ones."""
    table = [[] for _ in range(count)]
    for day, mask in enumerate(truth[:end]):
        if mask:
            points = table[mask.bit_length() - 1]
            if not points or points[-1] != day // 7:
                points.append(day // 7)
    return table


def allocate(table, keep=0):
    """Alternating paths preserve earlier assigned episodes but may move their checks."""
    owner = {}

    def free_slot(ep, seen):
        for week in table[ep]:
            if week in seen:
                continue
            seen.add(week)
            if week not in owner or free_slot(owner[week], seen):
                owner[week] = ep
                return True
        return False

    for i in range(len(table)):
        if keep & (1 << i):
            need(free_slot(i, set()))
    failures = dict.fromkeys(MISSES, 0)
    assigned = keep
    for i, weeks in enumerate(table):
        if keep & (1 << i):
            continue
        if free_slot(i, set()):
            failures["added"] += 1
            assigned |= 1 << i
        elif not weeks:
            failures["tail_only"] += 1
        elif len(weeks) == 1:
            failures["one_week"] += 1
        else:
            failures["contended"] += 1
    need(len(owner) == assigned.bit_count())
    return assigned, failures


def report(panel, dates):
    counts = Counter(first=0, later=0, blocks=0, fixed=0, maximum=0)
    misses = Counter(dict.fromkeys(MISSES, 0))
    traffic = {
        name: Counter(messages=0, bytes=0)
        for name in ("pair", "limited", "pulse", "daily")
    }
    stats = {
        tag: {
            name: Counter(hit=0, plus=0, minus=0, paid=0, early=0, missing=0)
            for name in METHODS
        }
        for tag in ("ok", "late")
    }
    for key, prices in panel.items():
        w = earlier.prepare(key, prices, dates)
        if w is None:
            continue
        counts["first"] += 1
        counts["later"] += w.later
        counts["blocks"] += w.end // 7
        counts["fixed"] += earlier.score(w, range(6, w.end, 7))[0].bit_count()
        records = []
        for absolute, value, previous, limited, pulse in route(
            prices[: w.prefix + w.end]
        ):
            if absolute < w.prefix:
                continue
            day = absolute - w.prefix
            records.append((day, value, previous, limited, pulse))
            n = (
                earlier.wire(*key, dates[absolute], previous, value)
                if previous
                else earlier.wire(*key, dates[absolute], value)
            )
            for name, live in (
                ("pair", previous),
                ("limited", limited),
                ("pulse", pulse),
                ("daily", True),
            ):
                if live:
                    traffic[name]["messages"] += 1
                    traffic[name]["bytes"] += n
        table = links(w.truth, w.end, w.later)
        maximum = allocate(table)[0].bit_count()
        counts["maximum"] += maximum
        for lag, tag in enumerate(("ok", "late")):
            visits = {}
            for name in METHODS:
                days = decisions(records, w.prices[: w.end], w.budget, name, lag)
                need(
                    len(days) == w.end // 7
                    and all(t // 7 == i for i, t in enumerate(days))
                )
                visits[name] = days
                hits, early = earlier.score(w, days)
                if name == "pair":
                    base = hits
                    if lag == 0:
                        kept, attr = allocate(table, base)
                        need(kept.bit_count() == maximum)
                        misses.update(attr)
                count = hits.bit_count()
                need(count <= maximum)
                if not lag and name in ("pulse", "daily"):
                    need(count == maximum)
                row = stats[tag][name]
                row["hit"] += count
                row["plus"] += (hits & ~base).bit_count()
                row["minus"] += (base & ~hits).bit_count()
                row["paid"] += len(days)
                row["early"] += early
                row["missing"] += sum(w.prices[d] <= 0 for d in days)
            if not lag:
                need(visits["pulse"] == visits["daily"])
    return {"counts": counts, "misses": misses, "traffic": traffic, "runs": stats}


def collect(cache):
    out = {"plan": src.digest(PLAN), "pulse_plan": src.digest(PULSE_PLAN)}
    for q, m in (("q2", 4), ("q3", 7)):
        panel, meta = src.read(cache, m)
        dates = [
            int((date(2024, m, 1) + timedelta(days=i)).strftime("%Y%m%d"))
            for i in range(meta["days"])
        ]
        out[q] = {"meta": meta, **report(panel, dates)}
        del panel
    return json.loads(json.dumps(out))


def nonnegative(row, keys):
    need(set(row) == set(keys) and all(type(n) is int and n >= 0 for n in row.values()))


def verify(out):
    need(out["plan"] == src.digest(PLAN) == PLAN_HASH)
    need(out["pulse_plan"] == src.digest(PULSE_PLAN) == PULSE_HASH)
    need(src.digest(earlier.RESULT) == earlier.PIN)
    ref = json.loads(earlier.RESULT.read_bytes())
    for q in ("q2", "q3"):
        part = out[q]
        counts, runs, misses, traffic = (
            part[k] for k in ("counts", "runs", "misses", "traffic")
        )
        need(part["meta"] == ref[q]["meta"])
        nonnegative(counts, ("first", "later", "blocks", "fixed", "maximum"))
        need(all(counts[k] == ref[q]["counts"][k] for k in counts if k != "maximum"))
        nonnegative(misses, MISSES)
        need(counts["fixed"] <= counts["maximum"] <= counts["later"])
        need(set(runs) == {"ok", "late"})
        need(set(traffic) == {"pair", "limited", "pulse", "daily"})
        for row in traffic.values():
            nonnegative(row, ("messages", "bytes"))
        for k in ("messages", "bytes"):
            need(
                traffic["pair"][k]
                <= traffic["limited"][k]
                <= traffic["pulse"][k]
                <= traffic["daily"][k]
            )
        orig = ref[q]["results"]["ok"]["pair"]
        need(traffic["pair"] == {"messages": orig["attempted"], "bytes": orig["bytes"]})
        need(orig["hit"] + sum(misses.values()) == counts["later"])
        need(orig["hit"] + misses["added"] == counts["maximum"])
        for tag, rows in runs.items():
            match = ref[q]["results"][tag]["pair"]
            need(all(rows["pair"][k] == match[k] for k in ("hit", "early")))
            need(rows["pair"]["plus"] == rows["pair"]["minus"] == 0)
            need(set(rows) == set(METHODS))
            for row in rows.values():
                nonnegative(row, ("hit", "plus", "minus", "paid", "early", "missing"))
                need(row["hit"] == match["hit"] + row["plus"] - row["minus"])
                need(row["hit"] <= counts["maximum"])
                need(row["plus"] <= row["hit"] and row["minus"] <= match["hit"])
                need(row["paid"] == counts["blocks"])
                need(max(row["early"], row["missing"] + row["hit"]) <= row["paid"])
        need(runs["ok"]["daily"] == runs["ok"]["pulse"])
        need(runs["ok"]["daily"]["hit"] == counts["maximum"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=src.CACHE)
    p.add_argument("--write", action="store_true")
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.write:
        out = collect(args.cache)
        verify(out)
        RESULT.write_text(json.dumps(out, sort_keys=True, indent=2) + "\n")
        print(src.digest(RESULT))
        return
    need(src.digest(RESULT) == PIN)
    out = json.loads(RESULT.read_bytes())
    verify(out)
    if args.replay:
        need(out == collect(args.cache))
    print("Fixed weekly inspection bounds and signal replays verified")


if __name__ == "__main__":
    main()
