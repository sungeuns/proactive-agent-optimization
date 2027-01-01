"""Two observations worth reporting? Offline replay, no identifiers in the report."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from optional import lead_history as lead
from optional import url_history as url

REPORT = url.OUT.with_name("revisit-history.json")
RETAIL = url.OUT.with_name("revisit-history-retail.json")
DATES = url.OUT.with_name("revisit-history-dates.json")
MODES = ("clean", "gap1", "old1", "old2", "alternate", "flat")
LIMITS = (1, 3, 7, 14, 28)
METHODS = (
    "once",
    "fresh",
    "two_fresh",
    "gap",
    "changed",
    "cheaper",
    "wait3",
    "wait7",
    "fresh_wait3",
    "fresh_cheaper",
    "blind",
    "two_blind",
    "two_low",
)
STRESS = ("fresh", "two_fresh", "gap", "blind", "two_blind")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent second-visit evidence")


def reference(line, cap):
    """Off-policy scoring. Ignore missing prices when delimiting observed episodes."""
    starts = []
    above = True
    for t in range(1, len(line)):
        price = line[t]
        if not price:
            continue
        if above and price <= cap:
            starts.append(t)
        above = price > cap
    return starts


def readings(line, first, mode):
    """Model a missing read, or an old above-cap anchor carrying its old timestamp."""
    require(mode in MODES)
    for t in range(first + 1, len(line)):
        lag = t - first
        if (mode == "gap1" and lag == 1) or (mode == "alternate" and lag % 2):
            yield t, t, 0
        elif (mode == "old1" and lag == 1) or (mode == "old2" and lag <= 2):
            yield t, 0, line[0]
        elif mode == "flat" and line[t]:
            yield t, t, line[first]
        else:
            yield t, t, line[t]


def decide(prices, cap, first, amount, per_day):
    """Only the first notification and the arriving observation stream are known."""
    answers = {}
    over = twice = seen_gap = False
    blind = twice_blind = False
    last_over = last_blind = last_low = False
    for t, observed, raw in prices:
        price = raw if observed == t else 0
        if price <= 0 or price > cap:
            last_low = False
            if price > cap:
                over = True
                twice |= last_over
            else:
                seen_gap = True
            if raw > cap:
                blind = True
                twice_blind |= last_blind
            last_over = price > cap
            last_blind = raw > cap
            continue
        later = t - first
        triggers = (
            False,
            over,
            twice,
            over or seen_gap,
            price != amount,
            price < amount,
            later >= 3 * per_day,
            later >= 7 * per_day,
            over and later >= 3 * per_day,
            over and price < amount,
            blind,
            twice_blind,
            over and last_low,
        )
        for name, flag in zip(METHODS, triggers, strict=True):
            if flag and name not in answers:
                answers[name] = t
        last_over = last_blind = False
        last_low = True
    return answers


def describe(history, line, cap, starts, n):
    first = starts[0]
    history["first"] += n
    history["post_first_slots"] += (len(line) - first - 1) * n
    history["post_first_known"] += sum(bool(p) for p in line[first + 1 :]) * n
    history["returns"] += (len(starts) - 1) * n
    history["third_or_more"] += (len(starts) > 2) * n
    history["followup_available"] += (first + 1 < len(line)) * n
    history["two_followups_available"] += (first + 2 < len(line)) * n
    if len(starts) == 1:
        history["over_without_return"] += any(p > cap for p in line[first + 1 :]) * n
        return
    second = starts[1]
    history["second"] += n
    between = line[first + 1 : second]
    history["gap_between"] += (0 in between) * n
    single = sum(p > cap for p in between) == 1
    history["one_over"] += single * n
    history["same_after_one_over"] += (single and line[first] == line[second]) * n
    history["same_price"] += (line[first] == line[second]) * n
    history["less"] += (line[first] > line[second]) * n
    history["more"] += (line[first] < line[second]) * n
    if second + 1 == len(line):
        successor = "end"
    else:
        price = line[second + 1]
        successor = "unknown" if price == 0 else "over" if price > cap else "eligible"
    history["next_" + successor] += n


def score(row, starts, t, fresh, length, n):
    """A dense match can be accidental when an agent did not observe the intervening high."""
    if not t:
        return
    row["sent"] += n
    row["saved_slots"] += (length - t - 1) * n
    if not fresh or fresh > t:
        row["unsupported"] += n
    if len(starts) == 1 or t < starts[1]:
        row["first_again"] += n
        if len(starts) >= 2:
            row["preempted"] += n
    elif t == starts[1]:
        row["exact"] += n
    elif len(starts) >= 3 and t >= starts[2]:
        row["later"] += n
    else:
        row["delayed"] += n


def evaluate(paths, per_day, percent):
    require(0 < percent < 100 and per_day > 0)
    history = Counter()
    limits = {str(days): Counter(slots=0, second=0, censored=0) for days in LIMITS}
    outcomes = {
        mode: {policy: Counter() for policy in (METHODS if mode == "clean" else STRESS)}
        for mode in MODES
    }
    for line, n in paths.items():
        require(n > 0 and len(line) > 1 and line[0] > 0 and min(line) >= 0)
        cap = line[0] * percent // 100
        history["enrolled"] += n
        history["slots"] += (len(line) - 1) * n
        history["known"] += (len(line) - 1 - line.count(0)) * n
        starts = reference(line, cap)
        if not starts:
            continue
        describe(history, line, cap, starts, n)
        first = starts[0]
        remaining = len(line) - first - 1
        delay = starts[1] - first if len(starts) > 1 else remaining + 1
        for days in LIMITS:
            limit = days * per_day
            stats = limits[str(days)]
            stats["slots"] += min(delay, remaining, limit) * n
            stats["second"] += (delay <= min(remaining, limit)) * n
            stats["censored"] += (remaining < min(limit, delay)) * n
        for mode, policies in outcomes.items():
            alerts = decide(
                readings(line, first, mode), cap, first, line[first], per_day
            )
            fresh = alerts.get("fresh")
            for name, row in policies.items():
                score(
                    row,
                    starts[:1] if mode == "flat" else starts,
                    alerts.get(name),
                    fresh,
                    len(line),
                    n,
                )
    return {"history": dict(history), "outcomes": outcomes, "limits": limits}


def goods():
    records = {}
    for name, data, first, per_day in (
        ("online", url.source.appliances(), 0, 4),
        ("field", url.daily(), 7, 1),
    ):
        paths, _ = url.enroll(data, first, per_day)
        records[name] = evaluate(paths, per_day, 90)
        print(name, records[name]["history"], flush=True)
    return records


# Full calendar months are required to follow registrations across month boundaries.
MONTHS = (
    ("2019-Oct", 31),
    ("2019-Nov", 30),
    ("2019-Dec", 31),
    ("2020-Jan", 31),
    ("2020-Feb", 29),
)
LONG = ("matched", "extended", "matched_last", "extended_last")


def month_series(directory, month, count):
    path = directory / (month + ".csv.gz")
    with path.open("rb") as raw:
        require(
            hashlib.file_digest(raw, "sha256").hexdigest() == lead.board.MONTHS[month]
        )
    daily = [{} for _ in range(count)]
    latest = [{} for _ in daily]
    seen = defaultdict(dict)
    with gzip.open(path, "rt", newline="") as raw:
        rows = csv.reader(raw)
        require(next(rows) == lead.pool.HEADER.split(","))
        for timestamp, event, item, _, _, _, value, owner, _ in rows:
            day = int(timestamp[8:10]) - 1
            require(0 <= day < count)
            if event != "view" and not (day < 10 and event == "purchase"):
                continue
            key = int(item)
            if day < 10:
                views = seen[owner]
                bit = 1 << day if event == "view" else 1024
                views[key] = views.get(key, 0) | bit
            if event == "view":
                amount = lead.pool.cents(value)
                prices = daily[day]
                prices[key] = amount if prices.get(key, amount) == amount else 0
                lead.pulse.record_latest(latest[day], key, timestamp[11:19], amount)
    bases = Counter()
    for items in seen.values():
        for key, bits in items.items():
            if bits < 1024 and bits.bit_count() >= 2:
                base = daily[bits.bit_length() - 1][key]
                if base:
                    bases[key, lead.amount(base, 250)] += 1
    return bases, daily, [{k: v[1] for k, v in day.items()} for day in latest]


def calendar_stats(events):
    def by_day(position):
        totals = Counter()
        products = Counter()
        for (month, sku, first, second), n in events.items():
            day = (first, second)[position]
            if day is not None:
                key = (date(2019, 10, 1) + timedelta(days=day)).isoformat()
                totals[key] += n
                products[key, sku] += n
        counts = Counter(day for day, sku in products)
        return {
            "days": totals,
            "distinct_by_day": counts,
            "peak_product_day": max(products.values(), default=0),
        }

    cohorts = defaultdict(Counter)
    ends = {}
    offset = 0
    for month, days in MONTHS:
        ends[month] = offset + 26
        offset += days
    for (month, sku, first, second), n in events.items():
        early = first <= ends[month]
        c = cohorts[month]
        c["first"] += n
        c["early_first"] += early * n
        c["second"] += (second is not None) * n
        c["early_first_returned"] += (early and second is not None) * n
        c["within_week"] += (second is not None and second - first <= 7) * n
    return {"first": by_day(0), "second": by_day(1), "cohorts": dict(cohorts)}


def cosmetics(directory):
    anchors = {}
    events = {"extended": Counter(), "extended_last": Counter()}
    series = {"main": [], "last": []}
    collection = {name: Counter() for name in ("main", "last", "no_november", *LONG)}
    for month, count in MONTHS:
        enrolled, daily, latest = month_series(directory, month, count)
        anchors[month] = (len(series["main"]) + 9, enrolled)
        series["main"].extend(daily)
        series["last"].extend(latest)
        print(month, flush=True)
    for month, (start, enrolled) in anchors.items():
        for name, prices in series.items():
            long = start + 77 < len(prices)
            suffix = "_last" if name == "last" else ""
            for (item, base), n in enrolled.items():
                if 0 < lead.amount(prices[start].get(item), 250) <= base * 95 // 100:
                    continue
                seq = tuple(
                    lead.amount(day.get(item), 250)
                    for day in prices[start + 1 : start + 78]
                )
                short = (base, *seq[:17])
                collection[name][short] += n
                if name == "main" and month != "2019-Nov":
                    collection["no_november"][short] += n
                if long:
                    collection["matched" + suffix][short] += n
                    label = "extended" + suffix
                    collection[label][(base, *seq)] += n
                    starts = reference((base, *seq), base * 95 // 100)
                    if starts:
                        first = start + starts[0]
                        second = start + starts[1] if len(starts) > 1 else None
                        events[label][month, item, first, second] += n
    return {name: evaluate(paths, 1, 95) for name, paths in collection.items()}, {
        label: calendar_stats(rows) for label, rows in events.items()
    }


def natural(row):
    return all(type(value) is int and value >= 0 for value in row.values())


def verify(panel, duration, per_day):
    require(set(panel) == {"history", "outcomes", "limits"})
    h = Counter(panel["history"])
    require(natural(h))
    require(h["slots"] == h["enrolled"] * duration * per_day)
    require(h["post_first_known"] <= h["post_first_slots"] <= h["slots"])
    require(h["post_first_known"] + h["first"] <= h["known"] <= h["slots"])
    require(h["third_or_more"] <= h["second"] <= h["returns"])
    require(h["third_or_more"] + h["second"] <= h["returns"])
    require(h["second"] + h["over_without_return"] <= h["first"] <= h["enrolled"])
    require(
        h["second"]
        <= h["two_followups_available"]
        <= h["followup_available"]
        <= h["first"]
    )
    require(h["same_price"] + h["less"] + h["more"] == h["second"])
    require(h["same_after_one_over"] <= min(h["one_over"], h["same_price"]))
    require(max(h["one_over"], h["gap_between"]) <= h["second"])
    require(
        sum(h["next_" + s] for s in ("over", "eligible", "unknown", "end"))
        == h["second"]
    )
    data = panel["outcomes"]
    require(set(data) == set(MODES))
    for mode, policies in data.items():
        require(set(policies) == set(METHODS if mode == "clean" else STRESS))
        for name, row in policies.items():
            require(natural(row))
            r = Counter(row)
            require(
                r["sent"]
                == r["first_again"] + r["exact"] + r["delayed"] + r["later"]
                <= h["first"]
            )
            require(r["preempted"] <= r["first_again"] <= r["unsupported"] <= r["sent"])
            require(
                r["preempted"] + r["exact"] + r["delayed"] + r["later"] <= h["second"]
            )
            require(r["later"] <= h["third_or_more"])
            require(r["saved_slots"] + r["sent"] <= h["post_first_slots"])
            if mode == "clean":
                require(r["first_again"] == r["unsupported"])
            if mode == "flat":
                require(r["first_again"] == r["sent"] and r["preempted"] == 0)
            if name in (
                "fresh",
                "two_fresh",
                "two_low",
                "fresh_wait3",
                "fresh_cheaper",
            ):
                require(r["unsupported"] == 0)
        if mode not in ("old1", "old2"):
            require(policies["fresh"] == policies["blind"])
            require(policies["two_fresh"] == policies["two_blind"])
    clean = data["clean"]
    require(not clean["once"])
    require(
        Counter(clean["fresh"])["sent"]
        == Counter(clean["fresh"])["exact"]
        == h["second"]
    )
    require(
        Counter(clean["gap"])["preempted"] + Counter(clean["gap"])["exact"]
        == h["second"]
    )
    require(Counter(clean["two_low"])["exact"] == 0)
    require(Counter(clean["fresh_cheaper"])["exact"] == h["less"])
    for name in ("fresh", "two_fresh", "gap"):
        require(data["gap1"][name] == data["old1"][name])
    require(data["old2"]["blind"] == data["old2"]["two_blind"])
    require(not data["flat"]["fresh"] and not data["flat"]["two_fresh"])
    require(set(panel["limits"]) == {str(d) for d in LIMITS})
    full = h["post_first_slots"] - Counter(clean["fresh"])["saved_slots"]
    previous = Counter()
    for days in LIMITS:
        row = panel["limits"][str(days)]
        require(natural(row) and set(row) == {"second", "slots", "censored"})
        require(
            previous["slots"] <= row["slots"] <= min(full, days * per_day * h["first"])
        )
        require(previous["second"] <= row["second"] <= h["second"])
        require(previous["censored"] <= row["censored"] <= h["first"] - row["second"])
        require(row["second"] * 2 <= row["slots"])
        if days >= duration:
            require(row["second"] == h["second"] and row["slots"] == full)
        previous = row


def validate(records, retail):
    previous = json.loads(url.OUT.read_bytes())["panels"]
    require(set(records) == set(previous))
    for name, panel in records.items():
        baseline = previous[name]
        verify(panel, url.DAYS, baseline["sample"]["slots_per_day"])
        prior = baseline["cuts"]["10"]["history"]
        h = panel["history"]
        require(
            h["enrolled"] == prior["watches"]
            and h["known"] == baseline["sample"]["valid_followups"]
        )
        require(h["first"] == prior["ever"] and h["returns"] == prior["reentries"])
        require(h["second"] == prior["reentered_watches"])
        require(h["slots"] - h["post_first_slots"] == prior["once_checks"])
    require(set(retail) == {"main", "last", "no_november", *LONG})
    short = json.loads(lead.SUMMARY.read_bytes())["comparisons"]
    for label, panel in retail.items():
        verify(panel, 77 if label.startswith("extended") else 17, 1)
        if label in short:
            counts = short[label]["counts"]
            require(panel["history"]["enrolled"] == counts["enrolled"])
            require(panel["history"]["first"] == counts["opportunities"])
    for suffix in ("", "_last"):
        brief = Counter(retail["matched" + suffix]["history"])
        extended = Counter(retail["extended" + suffix]["history"])
        require(brief["enrolled"] == extended["enrolled"])
        require(all(brief[k] <= extended[k] for k in ("first", "second", "returns")))


def validate_dates(retail, dates):
    require(set(dates) == {"extended", "extended_last"})
    for label, parts in dates.items():
        require(set(parts) == {"first", "second", "cohorts"})
        require(set(parts["cohorts"]) == {m for m, _ in MONTHS[:3]})
        totals = Counter()
        for c in parts["cohorts"].values():
            require(natural(c))
            require(c["early_first_returned"] <= c["early_first"] <= c["first"])
            require(
                max(c["early_first_returned"], c["within_week"])
                <= c["second"]
                <= c["first"]
            )
            totals.update(c)
        require(
            totals["early_first"]
            == retail[label.replace("extended", "matched")]["history"]["first"]
        )
        require(totals["within_week"] == retail[label]["limits"]["7"]["second"])
        for stage in ("first", "second"):
            stats = parts[stage]
            rows = stats["days"]
            distinct = stats["distinct_by_day"]
            require(natural(rows) and natural(distinct))
            require(set(rows) == set(distinct))
            require(
                sum(rows.values()) == totals[stage] == retail[label]["history"][stage]
            )
            peak = stats["peak_product_day"]
            require(0 < peak <= max(rows.values()))
            for day, n in rows.items():
                require(0 < distinct[day] <= n <= distinct[day] * peak)
                require(
                    date(2019, 10, 11) <= date.fromisoformat(day) <= date(2020, 2, 25)
                )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--goods", action="store_true", help="Replay the local 77-day panels"
    )
    cli.add_argument(
        "--cosmetics", type=Path, help="Replay five local monthly REES46 archives"
    )
    args = cli.parse_args()
    records = json.loads(REPORT.read_bytes())
    retail = json.loads(RETAIL.read_bytes())
    dates = json.loads(DATES.read_bytes())
    validate(records, retail)
    validate_dates(retail, dates)
    if args.goods:
        require(records == goods())
    if args.cosmetics:
        require((retail, dates) == cosmetics(args.cosmetics))
    for label, panel in (records | retail).items():
        history = Counter(panel["history"])
        print(
            label,
            "first",
            history["first"],
            "second",
            history["second"],
            "all returns",
            history["returns"],
        )


if __name__ == "__main__":
    main()
