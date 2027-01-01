"""Offline first observations of advertised starts following simulated consent."""

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from . import cutoff_history as history
from . import resend_history as mx

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/next-history-plan.ko.md"
PLAN_HASH = "b89acc6e6b128a3ad38b385004d46fdde8cb31930c90408f6c8fd022a620cefa"
REPORT = ROOT / "results/next-history.json"
ANCHORS = (date(2026, 11, 3), date(2026, 12, 2))
BUDGETS = (1, 2, 4, 0)  # zero denotes unlimited
MODES = ("base", "strict", "lower", "inclusive", "skip")
ARMS = (
    "setup_all",
    "setup_start",
    "all",
    "price",
    "cross",
    "gap",
    "end",
    "deadline_change",
    "signature",
    "signature_gap",
    "number",
    "start",
    "separate",
)
RESULTS = (
    "first",
    "late_same",
    "late_other",
    "miss",
    "silent",
    "setup",
    "checks",
    "empty_checks",
    "public",
    "no_cart",
    "wrong_if_price_only",
)
BINS = ("new_separate", "new_overlap", "reused_separate", "reused_overlap")
SUPPORT = ("same", "revised_amount", "over_cap", "changed", "absent", "last")
MISSING = object()


def require(ok):
    if not ok:
        raise ValueError("Inconsistent next-offer evidence")


def zeros(names):
    return Counter(dict.fromkeys(names, 0))


@dataclass(frozen=True)
class Scan:
    """The cart guard is modeled as able to inspect the same public facts."""

    number: str
    start: date
    end: date
    price: int

    @property
    def identity(self):
        return self.number, self.start


def calendar():
    rows = json.loads(history.promo.OUT.read_bytes())["rows_by_day"]
    return sorted(date.fromisoformat(d) for d in rows)


def panels(days, anchor):
    dates = [d for d in days if anchor <= d <= anchor + timedelta(days=23)]
    require(dates[0] == anchor and dates[-1] - anchor == timedelta(days=23))
    return dates


def listings(days, items, inclusive):
    index = history.single_index(days, items, inclusive)
    output = {}
    for day, offers in index.items():
        table = {}
        for key, unique in offers.items():
            if unique is None:
                table[key] = None
                continue
            number, offer, amount = unique
            require(amount > 0 and int(amount * 100) == amount * 100)
            table[key] = Scan(number, offer.start, offer.end, int(amount * 100))
        output[day] = table
    return output


def observed_days(size, skip):
    # Drop the first, third, ... intermediate reads. Preserve both endpoints.
    return tuple(i for i in range(1, size) if not skip or i % 2 == 0 or i == size - 1)


def expired(end, day, inclusive):
    return day > end if inclusive else day >= end


def label(old, offer, inclusive):
    return ("reused_" if old.number == offer.number else "new_") + (
        "separate" if expired(old.end, offer.start, inclusive) else "overlap"
    )


def support(trace, i, limit):
    if i + 1 == len(trace):
        return "last"
    now, after = trace[i : i + 2]
    if not isinstance(after, Scan):
        return "absent"
    if after.identity != now.identity:
        return "changed"
    if after.price > limit:
        return "over_cap"
    return "same" if after.price == now.price else "revised_amount"


def choose(dates, trace, mode):
    """Separate full observed labels from the dates available to each policy."""
    old = trace[0]
    inclusive = mode == "inclusive"
    cap = old.price * (95 if mode == "lower" else 100) // 100
    reads = observed_days(len(dates), mode == "skip")
    targets = []
    choices = {arm: [] for arm in ARMS if not arm.startswith("setup_")}
    previous = old
    gap = False
    for i, x in enumerate(trace[1:], 1):
        if not isinstance(x, Scan):
            if i in reads:
                gap = True
            continue
        within = x.price <= cap
        future = x.start > dates[0]
        separate = future and label(old, x, inclusive) == "new_separate"
        if within and (separate if mode == "strict" else future):
            targets.append(i)
        if i not in reads:
            continue
        if within:
            # Post-hoc strong control. Never use the advertised start here.
            changed = (x.price, x.end, x.number) != (
                previous.price,
                previous.end,
                previous.number,
            )
            triggers = {
                "signature": changed,
                "signature_gap": changed or gap,
                "all": True,
                "price": x.price != previous.price,
                "cross": previous.price > cap,
                "gap": gap or previous.price > cap,
                "end": expired(old.end, dates[i], inclusive),
                "deadline_change": x.end != previous.end,
                "number": x.number != old.number,
                "start": future,
                "separate": separate,
            }
            for name, yes in triggers.items():
                if yes:
                    choices[name].append(i)
        previous = x
        gap = False
    return targets, choices, reads, cap


def decision(selected, targets, trace, reads):
    """Record a short sufficient statistic once and reuse it at all budgets."""
    hit = 0
    grade = "silent" if not targets else "miss"
    for n, i in enumerate(selected, 1):
        if i in targets:
            hit = n
            if i == targets[0]:
                grade = "first"
            elif trace[i].identity == trace[targets[0]].identity:
                grade = "late_same"
            else:
                grade = "late_other"
            break
    return (
        tuple(reads.index(i) + 1 for i in selected[: hit or None]),
        hit,
        grade,
        bool(targets),
    )


def tally(paths, reads, budget, setup):
    """A successful guard stops the watch. Each checked cart costs 3 requests."""
    out = zeros(RESULTS)
    for (positions, hit, grade, target), n in paths.items():
        remaining = budget - int(setup) if budget else reads
        used = min(len(positions), remaining)
        good = bool(hit and hit <= used)
        steps = positions[used - 1] if used and (good or used == remaining) else reads
        if remaining == 0:
            steps = 0
        out[grade if good else "miss" if target else "silent"] += n
        out["setup"] += n * int(setup)
        out["checks"] += n * (used + int(setup))
        out["empty_checks"] += n * (used - int(good))
        out["no_cart"] += n * int(not setup and not used)
        out["public"] += n * (1 + steps)
        out["wrong_if_price_only"] += n * int(used > 0 and hit != 1)
    return out


def summarize(dates, table, mode):
    reads = observed_days(len(dates), mode == "skip")
    candidate = zeros(BINS)
    next_read = zeros(SUPPORT)
    target_dates, lead, elapsed = Counter(), Counter(), Counter()
    paths = {k: Counter() for k in ARMS if not k.startswith("setup_")}
    audit = zeros(
        (
            "enrolled",
            "excluded_multiple",
            "unknown",
            "multiple",
            "not_seen_again",
            "same_price",
            "lower_price",
            "old_extension",
            "old_missing_then_back",
            "no_above_quote",
            "seen_same_start_new_number",
        )
    )
    campaigns, products = set(), set()
    for key, initial in table[dates[0]].items():
        if initial is None:
            audit["excluded_multiple"] += 1
            continue
        audit["enrolled"] += 1
        trace = [table[d].get(key, MISSING) for d in dates]
        targets, choices, _, cap = choose(dates, trace, mode)
        audit["unknown"] += trace.count(MISSING)
        audit["multiple"] += trace.count(None)
        audit["not_seen_again"] += not any(isinstance(s, Scan) for s in trace[1:])
        first = targets[0] if targets else len(trace)
        before = trace[1:first]
        known = [s for s in before if isinstance(s, Scan)]
        audit["old_extension"] += any(
            s.identity == initial.identity and s.end > initial.end for s in known
        )
        audit["seen_same_start_new_number"] += any(
            s.start == initial.start and s.number != initial.number for s in known
        )
        audit["old_missing_then_back"] += any(
            not isinstance(prev, Scan)
            and isinstance(s, Scan)
            and s.identity == initial.identity
            for prev, s in zip(trace, before)
        )
        if targets:
            now = trace[first]
            campaigns.add(now.identity)
            products.add(key[1])
            candidate[label(initial, now, mode == "inclusive")] += 1
            next_read[support(trace, first, cap)] += 1
            target_dates[str(dates[first])] += 1
            lead[str((now.end - dates[first]).days)] += 1
            elapsed[str((dates[first] - now.start).days)] += 1
            audit["same_price"] += now.price == initial.price
            audit["lower_price"] += now.price < initial.price
            audit["no_above_quote"] += not any(s.price > cap for s in [initial, *known])
        for arm, selected in choices.items():
            paths[arm][decision(selected, targets, trace, reads)] += 1
    policies = {}
    for arm in ARMS:
        policies[arm] = {
            str(b) if b else "full": tally(
                paths[arm.removeprefix("setup_")],
                len(reads),
                b,
                arm.startswith("setup_"),
            )
            for b in (BUDGETS if mode == "base" else (2,))
        }
    return {
        "dates_read": [str(dates[i]) for i in (0, *reads)],
        "audit": audit,
        "first": candidate,
        "support": next_read,
        "target_dates": target_dates,
        "days_remaining": lead,
        "days_since_start": elapsed,
        "campaigns_across_branches": len(campaigns),
        "products_across_branches": len(products),
        "policies": policies,
    }


def build(folder, steam_path):
    days, items = history.read_offers(folder)
    require(sorted(days) == calendar())
    result = {}
    table = listings(days, items, False)
    inclusive = listings(days, items, True)
    for anchor in ANCHORS:
        dates = panels(calendar(), anchor)
        result[str(anchor)] = {
            mode: summarize(dates, inclusive if mode == "inclusive" else table, mode)
            for mode in MODES
        }
    return {
        "plan_sha256": PLAN_HASH,
        "promo_sha256": {str(k): v for k, v in history.promo.SHA.items()},
        "panels": result,
        "mx": mexican(steam_path),
    }


MX_DAYS = (7, 14, 21)
LOSS = ("none", "half", "all")
MX_ARMS = ("all", "cross", "regular", "marker")


def dropped(loss, app, t):
    if loss == "half":
        key = f"next-1|{app}|{t}".encode()
        return hashlib.sha256(key).digest()[0] < 128
    return loss == "all"


def mx_path(app, path, loss):
    """An archived list-price observation, not a verified checkout or event ID."""
    _, cap, original = path[0]
    require(0 < cap < original)
    prior = cap
    restored = known_regular = False
    constant = True
    counts = zeros(
        (
            "records",
            "regular",
            "lost",
            "zero",
            "found",
            "same_price",
            "same_list",
            "later_in_discount",
            "unchanged_since_setup",
        )
    )
    selected = {arm: [] for arm in MX_ARMS}
    chosen = None
    previous_regular = False
    for i, (t, price, base) in enumerate(path[1:], 1):
        counts["records"] += 1
        constant &= base == original
        if price == 0:
            counts["zero"] += 1
            previous_regular = False
            continue
        if price == base:
            counts["regular"] += 1
            restored = previous_regular = True
            if dropped(loss, app, t):
                counts["lost"] += 1
                continue
            known_regular = True
        elif price <= cap:
            if restored and chosen is None:
                chosen = i
                counts["found"] += 1
                counts["same_price"] += int(price == cap)
                counts["same_list"] += int(constant)
                counts["later_in_discount"] += int(not previous_regular)
                counts["unchanged_since_setup"] += int(prior == cap == price)
            selected["all"].append(i)
            if prior > cap:
                selected["cross"].append(i)
            if known_regular:
                selected["regular"].append(i)
            if restored:
                selected["marker"].append(i)
        prior = price
        previous_regular = price == base
    return counts, chosen, selected


def mexican(archive):
    table, stamps = mx.read_steam(archive)
    last = max(stamps)
    # Only events at or before enrollment choose each item. Fix a 21-day cohort.
    rows = {}
    for app, path in table.items():
        first = next((i for i, (t, p, b) in enumerate(path) if 0 < p < b), None)
        if first is not None and path[first][0] <= last - max(MX_DAYS) * 86400:
            rows[app] = path[first:]
    outcomes = {}
    for days in MX_DAYS:
        cases = {}
        for loss in LOSS:
            stats = Counter()
            peaks = Counter()
            groups = {
                arm: {
                    b: zeros(("first", "late", "checks", "reject", "same_list_first"))
                    for b in ("1", "full")
                }
                for arm in MX_ARMS
            }
            for app, path in rows.items():
                window = [r for r in path if r[0] <= path[0][0] + days * 86400]
                counts, target, selected = mx_path(app, window, loss)
                stats.update(counts)
                if target is not None:
                    peaks[window[target][0]] += 1
                for arm, candidates in selected.items():
                    for b, cost in groups[arm].items():
                        choices = candidates[:1] if b == "1" else candidates
                        # The policy keeps paying until its own first accepted
                        # candidate. Never stop on an unobserved successful date.
                        for i in choices:
                            cost["checks"] += 1
                            if target is None or i < target:
                                cost["reject"] += 1
                                continue
                            cost["first" if i == target else "late"] += 1
                            cost["same_list_first"] += counts["same_list"] * int(
                                i == target
                            )
                            break
            cases[loss] = {
                "audit": stats,
                "most_at_one_time": max(peaks.values(), default=0),
                "policies": groups,
            }
        outcomes[str(days)] = cases
    return {
        "sha256": mx.STEAM,
        "apps": len(table),
        "entries": sum(stamps.values()),
        "registered": len(rows),
        "windows": outcomes,
    }


def nonnegative(section):
    require(all(type(n) is int and n >= 0 for n in section.values()))


def verify_panel(panel, dates, mode):
    audit, first = panel["audit"], panel["first"]
    count = audit["enrolled"]
    targets = sum(first.values())
    nonnegative(audit)
    require(set(first) == set(BINS) and set(panel["support"]) == set(SUPPORT))
    require(targets == audit["same_price"] + audit["lower_price"] <= count)
    require(0 <= audit["no_above_quote"] <= targets)
    require(0 <= panel["campaigns_across_branches"] <= targets)
    require(0 <= panel["products_across_branches"] <= targets)
    for key in (
        "first",
        "support",
        "target_dates",
        "days_remaining",
        "days_since_start",
    ):
        nonnegative(panel[key])
        require(sum(panel[key].values()) == targets)
    require(set(panel["target_dates"]) <= set(map(str, dates[1:])))
    require(all(int(n) >= (mode != "inclusive") for n in panel["days_remaining"]))
    require(all(int(n) >= 0 for n in panel["days_since_start"]))
    reads = observed_days(len(dates), mode == "skip")
    require(panel["dates_read"] == [str(dates[i]) for i in (0, *reads)])
    policies = panel["policies"]
    require(set(policies) == set(ARMS))
    for arm, budgets in policies.items():
        keys = ("1", "2", "4", "full") if mode == "base" else ("2",)
        require(set(budgets) == set(keys))
        prior_first = prior_paid = 0
        for k in keys:
            d = budgets[k]
            require(set(d) == set(RESULTS))
            nonnegative(d)
            got = d["first"] + d["late_same"] + d["late_other"]
            require(got + d["miss"] == targets and d["silent"] == count - targets)
            require(d["setup"] == (count if arm.startswith("setup_") else 0))
            require(d["checks"] == got + d["empty_checks"] + d["setup"])
            cap = len(reads) + 1 if k == "full" else int(k)
            require(count <= d["public"] <= count * (len(reads) + 1))
            require(count - d["no_cart"] <= d["checks"] <= cap * (count - d["no_cart"]))
            require(d["wrong_if_price_only"] <= d["empty_checks"])
            require(d["first"] >= prior_first and d["checks"] >= prior_paid)
            prior_first, prior_paid = d["first"], d["checks"]
    if mode not in ("skip", "strict"):
        start = policies["start"]["2"]
        require(start["first"] == start["checks"] == targets)
    if mode == "strict":
        require(targets == first["new_separate"] == policies["separate"]["2"]["first"])
    if mode == "base":
        for arm in ("all", "start"):
            x, y = policies[arm]["full"], policies["setup_" + arm]["full"]
            require(x["first"] == y["first"] == targets)
            require(x["checks"] + count == y["checks"] and x["public"] == y["public"])


def verify(report):
    require(
        hashlib.sha256(PLAN.read_bytes()).hexdigest()
        == PLAN_HASH
        == report["plan_sha256"]
    )
    require({str(k): v for k, v in history.promo.SHA.items()} == report["promo_sha256"])
    require(set(report["panels"]) == set(map(str, ANCHORS)))
    for anchor in ANCHORS:
        modes = report["panels"][str(anchor)]
        require(set(modes) == set(MODES))
        for mode, panel in modes.items():
            verify_panel(panel, panels(calendar(), anchor), mode)
        for mode in ("skip", "strict", "lower"):
            require(
                modes[mode]["audit"]["enrolled"] == modes["base"]["audit"]["enrolled"]
            )
        require(modes["base"]["first"] == modes["skip"]["first"])
    data = report["mx"]
    require(
        data["sha256"] == mx.STEAM
        and data["apps"] == 184836
        and data["entries"] == 418939
    )
    require(set(data["windows"]) == set(map(str, MX_DAYS)))
    prior = 0
    for size in MX_DAYS:
        cases = data["windows"][str(size)]
        require(set(cases) == set(LOSS))
        found = cases["none"]["audit"]["found"]
        require(prior <= found <= data["registered"] <= data["apps"])
        prior = found
        for loss, panel in cases.items():
            a = panel["audit"]
            nonnegative(a)
            require(a["found"] == found and panel["most_at_one_time"] <= found)
            require(a["lost"] <= a["regular"] <= a["records"])
            require(a["same_price"] <= found and a["same_list"] <= found)
            require(loss != "all" or a["regular"] == a["lost"])
            require(loss != "none" or not a["lost"])
            arms = panel["policies"]
            require(set(arms) == set(MX_ARMS))
            for arm, limits in arms.items():
                require(set(limits) == {"1", "full"})
                for k, v in limits.items():
                    nonnegative(v)
                    require(v["same_list_first"] <= min(a["same_list"], v["first"]))
                    require(
                        v["first"] + v["late"] == v["checks"] - v["reject"] <= found
                    )
                    require(k != "1" or v["checks"] <= data["registered"])
                    if arm == "marker" or (arm == "regular" and loss == "none"):
                        require(v["first"] == v["checks"] == found)
                    if arm == "all" and k == "full":
                        require(v["first"] == found)
            require(arms["all"] == cases["none"]["policies"]["all"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", type=Path, nargs=2, metavar=("PROMO_FOLDER", "STEAM_ZIP")
    )
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write and not args.replay:
        parser.error("--write requires --replay")
    data = build(*args.replay) if args.replay else json.loads(REPORT.read_bytes())
    verify(data)
    if args.write:
        REPORT.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    elif args.replay:
        require(data == json.loads(REPORT.read_bytes()))
    for k, v in data["panels"].items():
        print(k, v["base"]["audit"]["enrolled"], dict(v["base"]["first"]))
    print(
        "MX",
        data["mx"]["registered"],
        data["mx"]["windows"]["21"]["none"]["audit"]["found"],
    )


if __name__ == "__main__":
    main()
