"""Offline replay of pinned Mexican Steam price history and a separate public promo panel."""

import argparse
import csv
import hashlib
import io
import itertools
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from zipfile import ZipFile

REV = "fda61b1bff0db746c35d06a12a9e7edfae0f12d8"
PREFIX = f"steam-price-history-{REV}/"
STEAM = "053b82628922f6b57c081c490c2513e4b683d86be502ff840f8b14bf5e2a1a51"
PROMOS = "49c8e708641f50ccd2be602c94fbc1258401552468d788a76af71011eedf1fe1"
RESULT = Path(__file__).resolve().parents[1] / "results/resend-history.json"
HOUR = 3600
WEEK = 168 * HOUR
START = date(2026, 10, 21)
DAYS = [(START + timedelta(days=i)).isoformat() for i in range(65)]


def check(ok):
    if not ok:
        raise ValueError("Input or historical aggregate mismatch")


def verify(archive, members, digest):
    h = hashlib.sha256()
    check(len(set(archive.namelist())) == len(archive.namelist()))
    for name in sorted(members):
        check(0 < archive.getinfo(name).file_size <= 12 * 1024**2)
        h.update(name.encode() + b"\x00" + archive.read(name) + b"\x00")
    check(h.hexdigest() == digest)


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def read_steam(path):
    with ZipFile(path) as archive:
        files = [PREFIX + f"data/MX/{b:03}.json" for b in range(256)]
        meta, low = PREFIX + "meta.json", PREFIX + "lows/MX.json"
        verify(archive, files + [meta, low], STEAM)
        m = json.loads(archive.read(meta))["countries"]["MX"]
        lows = json.loads(archive.read(low))
        table = {}
        for i, name in enumerate(files):
            for app, entry in json.loads(archive.read(name)).items():
                h = entry["h"]
                check(int(app) % 256 == i and app not in table and h)
                check(
                    all(
                        all(type(x) is int for x in (t, a, b)) and 0 <= a <= b and b > 0
                        for t, a, b in h
                    )
                )
                check(
                    all(
                        x[0] < y[0] and x[1:] != y[1:] for x, y in itertools.pairwise(h)
                    )
                )
                best = min(((a, t, b) for t, a, b in h if a < b), default=None)
                if best:
                    low_price, when, _, original = lows[app]
                    check((low_price, when, original) == best)
                else:
                    check(app not in lows)
                table[app] = h
    check(
        m["currency"] == "MXN" and m["apps"] == len(table) and m["withLow"] == len(lows)
    )
    check(set(lows) <= set(table))
    counts = Counter(t for h in table.values() for t, _, _ in h)
    check(min(counts) == m["since"] and max(counts) == m["lastRun"])
    return table, counts


def outcome(h, i, following, horizon, *, peak=None):
    t, price, base = h[i]
    later = h[i + 1 :]
    week = [r for r in later if r[0] <= t + WEEK]

    def invalid(a, b):
        return a >= b or a > price

    lost = next((u for u, a, b in later if invalid(a, b)), None)
    ended = next((u for u, a, b in later if a == b), None)
    raised = next((u for u, a, b in later if a > price), None)
    c = Counter()
    c["starts"] = 1
    c["stable_base"] = int(all(b == base for _, _, b in week))
    c["next_global_logged"] = int(bool(later and later[0][0] == following))
    c["next_global_lost"] = int(lost == following)
    c["next_record"] = int(bool(later))
    c["next_record_lost"] = int(bool(later and lost == later[0][0]))
    c["next_record_week"] = int(bool(week))
    c["next_record_week_lost"] = int(bool(week and lost == week[0][0]))
    for hours in (6, 24, 72, 168):
        cut = t + hours * HOUR
        state = next((r for r in reversed(week) if r[0] <= cut), h[i])
        c[f"stale_at_{hours}"] = int(invalid(*state[1:]))
        for label, at in (("lost", lost), ("ended", ended), ("raised", raised)):
            c[f"{label}_{hours}"] = int(at is not None and at <= cut)
    if horizon >= t + 2 * WEEK:
        c["observed_14d"] = 1
        for d in (7, 8, 10, 14):
            c[f"long_lost_{d}d"] = int(lost is not None and lost <= t + d * 24 * HOUR)
    if c["ended_168"] and ended + WEEK <= horizon:
        c["ended_followed_week"] = 1
        c["discount_back_week"] = int(
            any(ended < u <= ended + WEEK and a < b for u, a, b in later)
        )
    if c["lost_168"]:
        recovery = next(
            (u for u, a, b in later if u > lost and not invalid(a, b)), None
        )
        for hours in (24, 168):
            cutoff = lost + hours * HOUR
            c[f"loss_followed_{hours}"] = int(cutoff <= horizon)
            c[f"recovered_{hours}"] = int(
                cutoff <= horizon and recovery is not None and recovery <= cutoff
            )
        if c["recovered_168"]:
            c["back_at_peak"] = int(recovery == peak)
            c["same_base_at_return"] = int(
                any(u == recovery and b == base for u, a, b in later)
            )
            c["lower_at_return"] = int(
                any(u == recovery and a < price for u, a, b in later)
            )
    return c


def steam(table, counts):
    ticks = sorted(counts)
    horizon = ticks[-1]
    gaps = [b - a for a, b in itertools.pairwise(ticks)]
    # The largest raw sweep loads existing applications. Define peak on actual
    # eligible full-price -> discounted transitions to avoid this artifact.
    starts = Counter(
        t
        for h in table.values()
        if all(a > 0 for _, a, _ in h)
        for (_, prev, normal), (t, a, b) in itertools.pairwise(h)
        if prev == normal and a < b and horizon - t >= WEEK
    )
    peak = max(starts, key=starts.get)
    c = Counter()
    buckets = defaultdict(Counter)
    by_tick = defaultdict(Counter)
    next_time = dict(itertools.pairwise(ticks))
    gap_by_time = {
        t: max(g for u, g in zip(ticks, gaps) if t <= u < t + WEEK) for t in ticks[:-1]
    }
    for h in table.values():
        if any(not a for _, a, _ in h):
            c["apps_with_zero"] += 1
            continue
        c["already_discounted"] += h[0][1] < h[0][2]
        first = True
        for i in range(1, len(h)):
            t, a, b = h[i]
            _, before, normal = h[i - 1]
            if before != normal or a >= b:
                continue
            c["entered"] += 1
            if horizon - t < WEEK:
                c["insufficient_week"] += 1
                continue
            following = next_time[t]
            row = outcome(h, i, following, horizon, peak=peak)
            by_tick[t].update(row)
            buckets["all"].update(row)
            buckets["peak" if t == peak else "off_peak"].update(row)
            if first:
                buckets["first"].update(row)
            if row["stable_base"] and normal == b:
                buckets["same_regular"].update(row)
            if gap_by_time[t] <= 12 * HOUR:
                buckets["gaps_at_most_12h"].update(row)
            if t + 2 * WEEK < peak:
                buckets["week_before_peak"].update(row)
            if a * 2 <= b:
                buckets["half_or_more"].update(row)
            if following - t <= 6 * HOUR:
                buckets["next_within_6h"].update(row)
            else:
                buckets["next_after_6h"].update(row)
            first = False
    check(c["entered"] == buckets["all"]["starts"] + c["insufficient_week"])
    check(starts == {t: d["starts"] for t, d in by_tick.items()})
    # Keep only the distribution of events over sweeps, not individual apps or names.
    c["entry_ticks"] = len(by_tick)
    return {
        "source": {
            "sha256": STEAM,
            "revision": REV,
            "apps": len(table),
            "records": sum(counts.values()),
            "ticks": len(ticks),
            "first": stamp(ticks[0]),
            "last": stamp(horizon),
            "peak_tick": stamp(peak),
            "peak_records": counts[peak],
            "median_gap_seconds": median(gaps),
            "max_gap_seconds": max(gaps),
            "gaps_over_12h": sum(g > 12 * HOUR for g in gaps),
        },
        "screen": dict(c),
        "groups": dict(buckets),
    }


def read_promos(path):
    with ZipFile(path) as archive:
        stats = "analytics/daily_stats.csv"
        files = [f"history/promo_{d}.csv" for d in DAYS]
        verify(archive, files + [stats], PROMOS)

        def csv_rows(name):
            return list(csv.DictReader(io.StringIO(archive.read(name).decode())))

        stats_by_day = {row["date"]: row for row in csv_rows(stats)}
        panel = defaultdict(dict)
        sizes = Counter()
        for i, (d, f) in enumerate(zip(DAYS, files, strict=True)):
            rows = csv_rows(f)
            check(len(rows) == int(stats_by_day[d]["total_promos"]))
            for r in rows:
                site = r["source_site"]
                check(r["collect_date"] == d and site)
                sizes[site, i] += 1
                code = r["promo_code"].strip()
                if code:
                    daily = panel[site, i]
                    check(code not in daily)
                    end = r["valid_until"]
                    if end:
                        check(date.fromisoformat(end).isoformat() == end)
                    daily[code] = (r["source_url"], end)
    return panel, sizes


def promos(panel, sizes, days=DAYS):
    groups = defaultdict(Counter)
    seen = set()
    c = Counter()
    for (site, i), rows in sorted(panel.items()):
        for code, (url, end) in rows.items():
            c["coded"] += 1
            first = (site, code) not in seen
            seen.add((site, code))
            if i + 1 >= len(days):
                c["last_day"] += 1
                continue
            if not sizes[site, i + 1]:
                c["site_missing_next"] += 1
                continue

            def future(j, site=site, i=i, code=code):
                return panel.get((site, i + j), {}).get(code)

            lost = not future(1)
            power = Counter(observed=1, missing=int(lost))
            if lost and i + 8 < len(days):
                power["week_available"] += 1
                if all(sizes[site, i + j] > 0 for j in range(2, 9)):
                    power["week_complete"] += 1
                    returns = [future(j) for j in range(2, 9) if future(j)]
                    power["back_next"] = int(bool(future(2)))
                    power["back_week"] = int(bool(returns))
                    power["back_same_url"] = int(
                        bool(url and any(r[0] == url for r in returns))
                    )
                    power["back_before_end"] = int(
                        bool(
                            end
                            and any(
                                future(j) and days[i + j] <= end for j in range(2, 9)
                            )
                        )
                    )
            groups["all"].update(power)
            if first:
                groups["first"].update(power)
            groups[
                "past"
                if end and end < days[i]
                else "today"
                if end == days[i]
                else "future"
                if end
                else "undated"
            ].update(power)
            if sizes[site, i + 1] * 2 >= sizes[site, i]:
                groups["next_at_least_half"].update(power)
            if i + 8 < len(days) and all(
                sizes[site, i + j] * 2 >= sizes[site, i] for j in range(1, 9)
            ):
                groups["stable_8d"].update(power)
    c["unique"] = len(seen)
    check(
        c["coded"] == groups["all"]["observed"] + c["last_day"] + c["site_missing_next"]
    )
    return {
        "source": {
            "sha256": PROMOS,
            "first": days[0],
            "last": days[-1],
            "rows": sum(sizes.values()),
            "sites": len({k[0] for k in sizes}),
            "site_days": len(sizes),
        },
        "screen": dict(c),
        "groups": dict(groups),
    }


def verify_counts(table, panel, sizes, result):
    """Recompute core denominators, lapses and returns using independent SQL joins."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store = MEMORY")
        db.execute(
            "CREATE TABLE ticks(app TEXT, t INT, price INT, base INT, PRIMARY KEY(app,t)) WITHOUT ROWID"
        )
        db.executemany(
            "INSERT INTO ticks VALUES(?,?,?,?)",
            ((app, *tick) for app, h in table.items() for tick in h),
        )
        price = db.execute("""
        WITH prev AS (
          SELECT *,lag(price=base) OVER (PARTITION BY app ORDER BY t) was_full,
            min(price) OVER (PARTITION BY app) minimum FROM ticks
        ), lapse AS (
          SELECT a.app,a.t,a.price,min(b.t) lost
          FROM prev a LEFT JOIN ticks b ON a.app=b.app AND b.t>a.t AND b.t<=a.t+604800
            AND (b.price=b.base OR b.price>a.price)
          WHERE a.minimum>0 AND a.was_full=1 AND a.price<a.base AND a.t<= (SELECT MAX(t)-604800 FROM ticks)
          GROUP BY a.app,a.t
        )
        SELECT count(*),count(DISTINCT app),count(lost),
          sum(coalesce(lost <= t+86400,0)),
          sum(lost <= (SELECT max(t)-604800 FROM ticks)),
          sum(lost <= (SELECT max(t)-604800 FROM ticks) AND EXISTS (
            SELECT 1 FROM ticks c WHERE c.app=lapse.app AND c.t>lost AND c.t<=lost+604800
             AND c.price<c.base AND c.price<=lapse.price))
        FROM lapse""").fetchone()
        g = result["steam"]["groups"]
        row = g["all"]
        check(
            price
            == (
                row["starts"],
                g["first"]["starts"],
                row["lost_168"],
                row["lost_24"],
                row["loss_followed_168"],
                row["recovered_168"],
            )
        )
        db.execute("CREATE TABLE sites(site TEXT,d INT,PRIMARY KEY(site,d))")
        db.executemany("INSERT INTO sites VALUES(?,?)", sizes.keys())
        db.execute(
            "CREATE TABLE codes(site TEXT,d INT,code TEXT,PRIMARY KEY(site,d,code))"
        )
        db.executemany(
            "INSERT INTO codes VALUES(?,?,?)",
            ((site, d, code) for (site, d), rows in panel.items() for code in rows),
        )
        coupon = db.execute("""
        WITH flags AS (
          SELECT a.*,b.code IS NULL AS missing,
            (SELECT count(*) FROM sites s WHERE s.site=a.site AND s.d BETWEEN a.d+2 AND a.d+8)=7 AS full_week
          FROM codes a JOIN sites t ON t.site=a.site AND t.d=a.d+1
          LEFT JOIN codes b ON b.site=a.site AND b.d=a.d+1 AND b.code=a.code
        )
        SELECT count(*),sum(missing),sum(missing AND full_week),
          sum(missing AND full_week AND EXISTS (
            SELECT 1 FROM codes b WHERE b.site=flags.site AND b.code=flags.code AND b.d BETWEEN flags.d+2 AND flags.d+8))
        FROM flags""").fetchone()
        row = result["promos"]["groups"]["all"]
        check(
            coupon
            == tuple(
                row[key]
                for key in ("observed", "missing", "week_complete", "back_week")
            )
        )


def run(history, public):
    table, counts = read_steam(history)
    panel, sizes = read_promos(public)
    result = {"steam": steam(table, counts), "promos": promos(panel, sizes)}
    verify_counts(table, panel, sizes, result)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("history", type=Path)
    cli.add_argument("promos", type=Path)
    args = cli.parse_args()
    check(run(args.history, args.promos) == json.loads(RESULT.read_text()))
    print("Price history and independent promotion panel match the saved counts.")
