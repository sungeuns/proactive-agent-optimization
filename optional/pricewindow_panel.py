"""Actual gzip body costs for fresh common-price screens in three pinned months."""

import argparse
import csv
import gzip
import hashlib
import json
import zlib
from collections import Counter, defaultdict
from decimal import Decimal
from xml.etree import ElementTree

from tools.sale_times import require

from . import twin_panel as prior

OUT = prior.OUT.with_name("pricewindow-panel.json")
PIN = "e3af27f101ca20f714ff7cf0385cbc9853cb2039fb4c46266db4d20b53fe31aa"
START = 15
END = 29
LOST = 22
WINDOWS = (1, 7, 14)
LISTS = ("last", "w1", "w7", "w14")
FORMS = ("codes", "aliases")
MODES = ("html", "full", "changes", "adaptive", *LISTS, "screen_delta")


def load(month):
    path = prior.SOURCES / f"pricecatcher_{month}.csv"
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == prior.PINS[month])
    days = [{}]
    counts = [0]
    with path.open(encoding="utf-8-sig", newline="") as f:
        lines = csv.reader(f, strict=True)
        require(next(lines) == ["date", "premise_code", "item_code", "price"])
        row = next(lines, None)
        for day in range(1, END + 1):
            date = f"{month}-{day:02d}"
            rows = {}
            while row and row[0] == date:
                k = (int(row[1]), int(row[2]))
                p = Decimal(row[3]) * 100
                require(k not in rows and p == int(p) > 0)
                rows[k] = int(p)
                row = next(lines, None)
            require(not row or row[0] > date)
            if day == 1:
                keys = sorted(rows)
                catalog = dict(enumerate(keys, 1))
                aliases = {k: i for i, k in catalog.items()}
            days.append({aliases[k]: v for k, v in rows.items() if k in aliases})
            counts.append(len(rows))
    return catalog, days, counts


def screens(history, t):
    today = history[t]
    last = {}
    for row in history[1:t]:
        last.update(row)
    result = {"last": prior.falls(last, today)}
    high = {}
    for age in range(1, 15):
        for k, v in history[t - age].items():
            if v > high.get(k, 0):
                high[k] = v
        if age in WINDOWS:
            result["w" + str(age)] = prior.falls(high, today)
    require(result["w1"] <= result["w7"] <= result["w14"])
    return {k: {i: today[i] for i in keys} for k, keys in result.items()}


def body(day, mode, rows):
    if mode.startswith("html"):
        text = f"<table><caption>{day} {mode}</caption><tbody>"
        text += "".join(
            "<tr>"
            + "".join(f"<td>{v if v is not None else '-'}</td>" for v in row)
            + "</tr>"
            for row in rows
        )
        packed = gzip.compress(
            (text + "</tbody></table>").encode(), compresslevel=6, mtime=0
        )
        table = ElementTree.fromstring(gzip.decompress(packed))
        require(table[0].text == f"{day} {mode}")
        require(
            [[int(td.text) if td.text != "-" else None for td in tr] for tr in table[1]]
            == rows
        )
    else:
        base = day - 1 if mode in ("changes", "patch") else 0
        data = [day, base, mode, rows]
        packed = gzip.compress(
            json.dumps(data, separators=(",", ":")).encode(), compresslevel=6, mtime=0
        )
        require(json.loads(gzip.decompress(packed)) == data)
    return len(packed)


def packet(day, mode, prices, catalog=None):
    if catalog is None:
        rows = [[k, prices[k]] for k in sorted(prices)]
    else:
        rows = [[*catalog[k], prices[k]] for k in sorted(prices)]
    return body(day, mode, rows)


def apply(state, delta):
    out = state.copy()
    for k, v in delta.items():
        if v is None:
            del out[k]
        else:
            out[k] = v
    return out


def wire(day, history, catalog, lists, previous, form):
    now = history[day]
    columns = catalog if form == "codes" else None
    sizes = {m: packet(day, m, now, columns) for m in ("html", "full")}
    if columns:
        sizes.update(setup=sizes["full"], html_setup=sizes["html"])
    else:
        directory = [[*catalog[k], now.get(k)] for k in sorted(catalog)]
        require(
            {i + 1: p for i, (_, _, p) in enumerate(directory) if p is not None} == now
        )
        sizes["setup"] = body(day, "setup", directory)
        sizes["html_setup"] = body(day, "html_setup", directory)
    if day == START:
        return sizes
    for m, selected in lists.items():
        sizes[m] = packet(day, m, selected, columns)
    for m, base, target in [
        ("changes", history[day - 1], now),
        ("patch", previous, lists["w14"]),
    ]:
        delta = prior.difference(base, target)
        require(apply(base, delta) == target)
        sizes[m] = packet(day, m, delta, columns)
    return sizes


def register_score(days, lists):
    starts = {"one": range(START, START + 1), "staggered": range(START, END)}
    out = {}
    for label, registrations in starts.items():
        s = Counter()
        for start in registrations:
            s["registered"] += len(days[start])
            seen = set()
            for day in range(start + 1, END + 1):
                lower = prior.falls(days[start], days[day])
                first = lower - seen
                seen.update(lower)
                s["cheaper"] += len(lower)
                s["first"] += len(first)
                for m in LISTS:
                    prices = lists[day][m]
                    found = lower & prices.keys()
                    s[m] += len(found)
                    s[m + "_first"] += len(first & prices.keys())
                for w in WINDOWS:
                    if day - start <= w:
                        require(lower <= lists[day]["w" + str(w)].keys())
                        s["inside_" + str(w)] += len(lower)
                if label == "one":
                    for k in lower:
                        p = days[day][k]
                        old = days[day - 1].get(k)
                        typ = (
                            "gap"
                            if old is None
                            else "same"
                            if p == old
                            else "up"
                            if p > old
                            else "down"
                        )
                        s[typ] += 1
                        s["last_" + typ] += int(k in lists[day]["last"])
                        s["first_" + typ] += int(k in first)
        out[label] = dict(s)
    return out


def recovery(days, lists, missed):
    start = days[START]
    lost = prior.falls(start, days[missed])
    next_lower = prior.falls(start, days[missed + 1])
    still = lost & next_lower
    return {
        "lost": len(lost),
        "next": len(next_lower),
        "still": len(still),
        "absent": len(lost - days[missed + 1].keys()),
        "recovered": {m: len(still & lists[missed + 1][m].keys()) for m in LISTS},
    }


def first_loss(days):
    """Post hoc. Lose one send on the first cheaper date, never its source observation."""
    start = days[START]
    last = start.copy()
    earlier = set()
    fresh = {}
    drops = {}
    first = {}
    for d in range(START + 1, END + 1):
        fresh[d] = prior.falls(start, days[d])
        drops[d] = prior.falls(last, days[d]) & fresh[d]
        first[d] = fresh[d] - earlier
        require(first[d] <= drops[d])
        earlier.update(fresh[d])
        last.update(days[d])
    out = {}
    for lost in range(17, 29):
        affected = first[lost]
        surviving = affected & fresh[lost + 1]
        unknown = affected - days[lost + 1].keys()
        rebound = affected - surviving - unknown
        row = {
            "first": len(affected),
            "same_next": len(surviving),
            "absent": len(unknown),
            "not_lower": len(rebound),
        }
        for label, group in (("all", affected), ("still", surviving)):
            found = {}
            for mode, series in (("last", drops), ("w14", fresh)):
                # Through day 29 the enrollment itself remains within 14 days.
                hits = {}
                for d in range(lost + 1, END + 1):
                    matched = group & series[d] - hits.keys()
                    row[f"{label}_{mode}_d{d - lost}"] = len(matched)
                    hits.update(dict.fromkeys(matched, d))
                row[f"{label}_{mode}_missing"] = len(group) - len(hits)
                found[mode] = hits
            baseline = found["last"]
            full = found["w14"]
            require(all(full[k] <= day for k, day in baseline.items()))
            row[label + "_earlier"] = sum(full[k] < day for k, day in baseline.items())
            row[label + "_only"] = len(full) - len(baseline)
        out[str(lost)] = row
    require(
        sum(v["first"] for v in out.values()) + len(first[16]) + len(first[29])
        == len(earlier)
    )
    return out


def combined_losses(months):
    rows = {}
    for d in range(17, 29):
        total = Counter()
        for m in months.values():
            total.update(m["first_loss"][str(d)])
        rows[str(d)] = dict(total)
    return rows


def check_losses(rows):
    require(set(rows) == {str(d) for d in range(17, 29)})
    for key, row in rows.items():
        require(all(type(v) is int and v >= 0 for v in row.values()))
        require(row["first"] == row["same_next"] + row["absent"] + row["not_lower"])
        require(row["still_w14_d1"] == row["all_w14_d1"] == row["same_next"])
        require(row["still_last_d1"] == row["all_last_d1"])
        for label, n in (("all", row["first"]), ("still", row["same_next"])):
            for mode in ("last", "w14"):
                require(
                    sum(
                        row[f"{label}_{mode}_d{offset}"]
                        for offset in range(1, END - int(key) + 1)
                    )
                    + row[f"{label}_{mode}_missing"]
                    == n
                )
            require(
                row[label + "_only"]
                == row[label + "_last_missing"] - row[label + "_w14_missing"]
            )
            require(
                row[label + "_earlier"] + row[label + "_last_d1"]
                <= n - row[label + "_last_missing"]
            )
        require(
            row["still_earlier"] + row["still_last_d1"] + row["still_only"]
            == row["same_next"]
        )


def sellers(catalog, days, lists):
    # One response per store per day, with only the numeric item key.
    ids = defaultdict(dict)
    for alias, (seller, item) in catalog.items():
        ids[seller][item] = alias
    profiles = []
    for row in ids.values():

        def sample(prices, row=row):
            return {item: prices[a] for item, a in row.items() if a in prices}

        previous = sample(days[START])
        if not previous:
            continue
        setup = packet(START, "full", previous)
        adaptive = screen = full = 0
        for day in range(START + 1, END + 1):
            now = sample(days[day])
            delta = prior.difference(previous, now)
            snapshot = packet(day, "full", now)
            adaptive += min(snapshot, packet(day, "changes", delta))
            screen += packet(day, "w14", sample(lists[day]["w14"]))
            full += snapshot
            previous = now
        profiles.append((setup, adaptive, screen, full))
    result = {
        "stores": len(profiles),
        "skipped_no_registration": len(ids) - len(profiles),
    }
    for n, name in [(0, "warm"), (1, "setup")]:
        ratios = sorted(
            (adaptive + n * initial) * 1000 // (screen + n * initial)
            for initial, adaptive, screen, _ in profiles
        )
        result[name] = {
            "adaptive": sum(a + n * i for i, a, s, f in profiles),
            "screen": sum(s + n * i for i, a, s, f in profiles),
            "full": sum(f + n * i for i, a, s, f in profiles),
            "percentiles_per_mille": [
                ratios[(len(ratios) * p - 1) // 100] for p in (10, 50, 90)
            ],
            "smaller": sum(a > s for i, a, s, f in profiles),
            "ten": sum(r >= 10000 for r in ratios),
        }
    return result


def measure(month):
    catalog, days, counts = load(month)
    print(month, "prices", flush=True)
    lists = {d: screens(days, d) for d in range(START + 1, END + 1)}
    source = {
        "source_rows": sum(counts),
        "observed": sum(map(len, days)),
        "directory": len(catalog),
        "score": register_score(days, lists),
        "loss": recovery(days, lists, LOST),
        "first_loss": first_loss(days),
    }
    records = []
    for day in range(START, END + 1):
        now = days[day]
        picked = lists.get(day, {})
        row = {
            "day": day,
            "observed": len(now),
            "changes": len(prior.difference(days[day - 1], now)),
            "sent": {k: len(v) for k, v in picked.items()},
        }
        for fmt in FORMS:
            row[fmt] = wire(
                day, days, catalog, picked, lists.get(day - 1, {}).get("w14", {}), fmt
            )
        records.append(row)
    print(month, "panels", flush=True)
    return {**source, "days": records, "sellers": sellers(catalog, days, lists)}


def capture():
    months = {}
    for month in prior.PINS:
        months[month] = measure(month)
        print(month, "stores", flush=True)
    return {"pins": prior.PINS, "zlib": zlib.ZLIB_RUNTIME_VERSION, "months": months}


def cost(records, fmt, mode, staggered=False):
    require(fmt in FORMS and mode in MODES)
    starts = range(len(records) - 1) if staggered else [0]
    setup = warm = lost = restore = days = 0
    for register in starts:
        setup += records[register][fmt]["html_setup" if mode == "html" else "setup"]
        for i in range(register + 1, len(records)):
            r = records[i][fmt]
            if mode == "adaptive":
                amount = min(r["full"], r["changes"])
            elif mode == "screen_delta":
                amount = r["w14"] if i == register + 1 else min(r["w14"], r["patch"])
            else:
                amount = r[mode]
            days += 1
            warm += amount
            if records[i]["day"] == LOST:
                lost += amount
            if records[register]["day"] < LOST and records[i]["day"] == LOST + 1:
                if mode in ("adaptive", "changes"):
                    restore += r["full"] - amount
                elif mode == "screen_delta":
                    restore += r["w14"] - amount
    return {
        "days": days,
        "warm": warm,
        "setup": setup,
        "inclusive": warm + setup,
        "lost": lost,
        "recovery_extra": restore,
        "sent_with_gap": warm + setup + restore,
    }


def totals(months):
    result = {}
    for fmt in FORMS:
        subtotal = {}
        for key, staggered in [("one", False), ("staggered", True)]:
            measures = {}
            for mode in MODES:
                row = Counter()
                for month in months.values():
                    row.update(cost(month["days"], fmt, mode, staggered))
                measures[mode] = dict(row)
            subtotal[key] = measures
        result[fmt] = subtotal
    for key in ("one", "staggered"):
        score = Counter()
        for month in months.values():
            score.update(month["score"][key])
        result[key] = dict(score)
    result["first_loss"] = combined_losses(months)
    return result


def verify(data):
    require(data["pins"] == prior.PINS and set(data["months"]) == set(prior.PINS))
    require(data["total"] == totals(data["months"]))
    twin = prior.verify()["months"]
    for month, r in data["months"].items():
        require(r["directory"] == twin[month]["daily"][0]["counts"]["current"])
        require(len(r["days"]) == END - START + 1)
        require(
            r["days"][0]["observed"] == twin[month]["daily"][-1]["counts"]["current"]
        )
        require(
            r["source_rows"] >= r["observed"] >= sum(d["observed"] for d in r["days"])
        )
        for day, row in enumerate(r["days"], START):
            require(row["day"] == day and 0 <= row["observed"] <= r["directory"])
            require(0 <= row["changes"] <= r["directory"])
            for form in FORMS:
                require(all(type(n) is int and n > 0 for n in row[form].values()))
            s = row["sent"]
            if day > START:
                require(0 <= s["w1"] <= s["w7"] <= s["w14"] <= row["observed"])
                require(s["w1"] <= s["last"] <= row["observed"])
        for label, s in r["score"].items():
            require(
                s["registered"]
                == sum(d["observed"] for d in r["days"][: 1 if label == "one" else -1])
            )
            require(s["first"] <= s["registered"])
            require(s["inside_1"] <= s["inside_7"] <= s["inside_14"] == s["cheaper"])
            require(s["w1"] <= s["w7"] <= s["w14"] == s["cheaper"])
            require(s["w1_first"] <= s["w7_first"] <= s["w14_first"] == s["first"])
            for w in WINDOWS:
                require(s["inside_" + str(w)] <= s["w" + str(w)])
            require(s["w1"] <= s["last"] <= s["cheaper"])
            if label == "one":
                for prefix, goal in [
                    ("", "cheaper"),
                    ("first_", "first"),
                    ("last_", "last"),
                ]:
                    require(
                        sum(s.get(prefix + k, 0) for k in ("down", "same", "up", "gap"))
                        == s[goal]
                    )
                require(s["down"] == s["w1"])
        check_losses(r["first_loss"])
        gap = r["loss"]
        cut = r["first_loss"][str(LOST)]
        require(cut["first"] <= gap["lost"] and cut["same_next"] <= gap["still"])
        require(cut["still_last_d1"] <= gap["recovered"]["last"])
        require(
            gap["still"] + gap["absent"] <= gap["lost"] and gap["still"] <= gap["next"]
        )
        require(gap["recovered"]["w14"] == gap["still"])
        for basis in ("warm", "setup"):
            sellers = r["sellers"][basis]
            require(0 <= sellers["ten"] <= sellers["smaller"] <= r["sellers"]["stores"])
            require(sellers["adaptive"] <= sellers["full"])
            require(
                sellers["percentiles_per_mille"]
                == sorted(sellers["percentiles_per_mille"])
            )
    return data


def build():
    data = capture()
    data["total"] = totals(data["months"])
    return verify(data)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--replay", action="store_true")
    flags = args.parse_args()
    if flags.record:
        OUT.write_text(json.dumps(build(), sort_keys=True, indent=2) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print("Pricewindow panel", digest)
    if not flags.record:
        require(digest == PIN)
    saved = verify(json.loads(raw))
    if flags.replay:
        require(saved == build())


if __name__ == "__main__":
    main()
