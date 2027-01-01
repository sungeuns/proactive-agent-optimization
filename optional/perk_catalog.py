"""Recompute historical public promotion aggregates from two pinned promoPulse archives.

No network or checkout. Only counts, source domain labels, dates and archive hashes leave
the replay. Keys, descriptions, codes and source URLs are never written or displayed.
"""

import argparse
import csv
import hashlib
import io
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

OUT = Path(__file__).resolve().parents[1] / "results/perk-catalog.json"
DIGESTS = {
    120: "3d88bc90900b445e8c69bb19e17b115e850caa6e03521128f19b991028e57555",
    210: "3e24b747e982e70335311ceda59db4880fa010c0abe60b3b7057668c83881587",
}
COLUMNS = [
    "title",
    "promo_code",
    "discount_value",
    "discount_type",
    "source_site",
    "source_url",
    "valid_from",
    "valid_until",
    "description",
    "collect_date",
]
TYPES = ("percent", "fixed", "free_shipping", "bogo", "other")
DOLLAR = r"\$\s*\d[\d,]*(?:\.\d+)?"
# Surface signals, not a parser of legally binding terms or of the customer's eligibility.
FLOOR = re.compile(
    rf"(?:\b(?:minimum(?:\s+(?:purchase|order|spend))?|spend|orders?\s+(?:of|over|above)|purchases?\s+(?:of|over|above)|when you spend|on orders? of at least)\s*(?:of\s+)?{DOLLAR}"
    rf"|{DOLLAR}\s*(?:\+|(?:or|and)\s+(?:more|above|up|over)\b))"
)
FLAGS = {
    "floor": FLOOR,
    "units": re.compile(
        r"\b(?:buy|purchase)\s+(?:\d+|one|two|three)\b(?![.,]\d|\s*(?:%|percent\b|off\b|x\s*\d))"
        r"|\b(?:bogo|buy one get one)\b|\b\d+\s+(?:or more\s+)?(?:items?|units?|products?|packs?)\b"
    ),
    "audience": re.compile(
        r"\b(?:members?(?:ship)?|subscribers?|rewards?|loyalty|first[- ](?:time|order|purchase)|new customers?|new users?|app[- ]only)\b"
    ),
    "exceptions": re.compile(
        r"\b(?:exclud\w*|exclusions?|except|restrictions?|cannot be combined|not valid|not combinable)\b"
    ),
    "upto": re.compile(r"\bup to\s*\$?\s*\d"),
    "shipping": re.compile(
        r"\b(?:free|complimentary)\s+(?:(?:standard|ground|economy|domestic|two[- ]day)\s+)?(?:shipping|delivery)\b|\bships?\s+(?:for\s+)?free\b"
    ),
    "code_word": re.compile(r"\bcodes?\b"),
    "no_code": re.compile(
        r"\b(?:no (?:promo |coupon )?code(?: is)? (?:required|needed|necessary)|without (?:a )?(?:promo |coupon )?code)\b"
    ),
}
RISK = frozenset(("floor", "units", "audience", "exceptions", "upto"))
ONE_DAY = timedelta(days=1)


def check(ok):
    if not ok:
        raise ValueError("Historical source or aggregate mismatch")


def compact(s):
    return " ".join(s.casefold().split())


def day(s):
    if not s:
        return None
    try:
        x = date.fromisoformat(s)
    except ValueError:
        return None
    return x if x.isoformat() == s else None


@dataclass(frozen=True, repr=False)
class Promo:
    when: date
    site: str
    code: str
    kind: str
    number: Decimal | None
    start: str
    end: str
    title: str
    description: str
    url: str
    flags: frozenset
    minima: frozenset

    @property
    def key(self):
        if self.code:
            return self.site, self.code
        return self.site, self.title, self.url, self.end

    @property
    def scalar(self):
        return (
            self.number is not None
            and self.number > 0
            and (
                self.kind == "fixed" or (self.kind == "percent" and self.number <= 100)
            )
        )

    @property
    def dates(self):
        return self.start, self.end

    @property
    def words(self):
        return compact(self.title), compact(self.description)

    @property
    def markers(self):
        return self.flags & RISK, self.minima, "shipping" in self.flags


def parse(row):
    collected = day(row["collect_date"])
    site = row["source_site"].strip().lower()
    kind = row["discount_type"]
    check(collected and site and kind in TYPES)
    value = Decimal(row["discount_value"]) if row["discount_value"] else None
    check(value is None or value.is_finite())
    texts = (compact(row["title"]), compact(row["description"]))
    flags = frozenset(
        k for k, pat in FLAGS.items() if any(pat.search(line) for line in texts)
    )
    minima = frozenset(
        Decimal(a[1:].replace(",", "").strip())
        for txt in texts
        for hit in FLOOR.finditer(txt)
        for a in re.findall(DOLLAR, hit.group())
    )
    return Promo(
        collected,
        site,
        row["promo_code"].strip(),
        kind,
        value,
        row["valid_from"],
        row["valid_until"],
        row["title"],
        row["description"],
        row["source_url"],
        flags,
        minima,
    )


def metrics(group):
    counts = Counter()
    for r in group:
        counts["rows"] += 1
        counts[r.kind] += 1
        counts["coded"] += bool(r.code)
        counts["scalar"] += r.scalar
        counts["number"] += r.number is not None
        counts["positive"] += r.number is not None and r.number > 0
        counts["number_non_scalar"] += r.number is not None and not r.scalar
        counts["scalar_type_missing"] += r.kind in ("percent", "fixed") and not r.scalar
        counts["blank_description"] += not compact(r.description)
        begin, stop = day(r.start), day(r.end)
        counts["start"] += begin is not None
        counts["end"] += stop is not None
        counts["date_invalid"] += bool((r.start and not begin) or (r.end and not stop))
        counts["past"] += bool(stop and stop < r.when)
        counts["today"] += stop == r.when
        counts["future"] += bool(stop and stop > r.when)
        counts["coded_until"] += bool(r.code and stop and stop >= r.when)
        counts["scalar_coded_until"] += bool(
            r.scalar and r.code and stop and stop >= r.when
        )
        counts["term_signal"] += bool(r.flags & RISK)
        counts["scalar_signal"] += bool(r.scalar and r.flags & RISK)
        counts["uncoded_mentions"] += not r.code and "code_word" in r.flags
        counts["uncoded_without_denial"] += (
            not r.code and "code_word" in r.flags and "no_code" not in r.flags
        )
        counts["shipping_extra"] += r.kind != "free_shipping" and "shipping" in r.flags
        counts["shipping_missing"] += (
            r.kind == "free_shipping" and "shipping" not in r.flags
        )
        for flag in FLAGS:
            counts[flag] += flag in r.flags
    return {key: counts[key] for key in sorted(set(counts) | set(TYPES) | {"rows"})}


def changes(rows, *, stable_url=False):
    panel = defaultdict(dict)
    for r in rows:
        same = panel[r.site, r.when]
        if r.code:
            check(r.code not in same)
            same[r.code] = r
    counts = Counter()
    for (site, t), current in panel.items():
        prev = panel.get((site, t - ONE_DAY))
        if prev is None:
            counts["unpaired"] += len(current)
            continue
        counts["pairs"] += 1
        counts["coded_now"] += len(current)
        counts["arrive"] += len(current.keys() - prev.keys())
        counts["gone"] += len(prev.keys() - current.keys())
        for code in current.keys() & prev.keys():
            old, new = prev[code], current[code]
            if stable_url and (new.url != old.url or not new.url):
                continue
            value = (new.kind, new.number) != (old.kind, old.number)
            validity = new.dates != old.dates
            marked = new.markers != old.markers
            words = new.words != old.words
            counts["same_code"] += 1
            counts["numeric_change"] += value
            counts["numeric_or_dates"] += value or validity
            counts["numeric_dates_or_markers"] += value or validity or marked
            counts["any"] += value or validity or words
            counts["words_only"] += words and not (value or validity or marked)
            counts["marker_only"] += marked and not (value or validity)
            counts["floor_only"] += not (value or validity) and new.minima != old.minima
            counts["floor_both"] += bool(
                not (value or validity)
                and new.minima
                and old.minima
                and new.minima != old.minima
            )
            counts["same_code_new_url"] += new.url != old.url
    if stable_url:
        for name in ("unpaired", "arrive", "gone", "pairs", "coded_now"):
            counts.pop(name, None)
    return dict(sorted(counts.items()))


def analyze(rows):
    first = {}
    seen = set()
    sites = defaultdict(list)
    for r in rows:
        key = (r.key, r.when)
        check(key not in seen)
        seen.add(key)
        if r.key not in first or r.when < first[r.key].when:
            first[r.key] = r
        sites[r.site].append(r)
    return {
        "all": metrics(rows),
        "first": metrics(first.values()),
        "coded": metrics(r for r in rows if r.code),
        "coded_first": metrics(r for r in first.values() if r.code),
        "by_type": {kind: metrics(r for r in rows if r.kind == kind) for kind in TYPES},
        "by_site": {site: metrics(bucket) for site, bucket in sites.items()},
        "changes": changes(rows),
        "changes_stable_url": changes(rows, stable_url=True),
    }


def verify_sql(rows, result):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE TABLE daily (site TEXT, dt TEXT, code TEXT, kind TEXT, amt TEXT, start TEXT, finish TEXT)"
        )
        db.executemany(
            "INSERT INTO daily VALUES(?,?,?,?,?,?,?)",
            [
                (
                    r["source_site"],
                    r["collect_date"],
                    r["promo_code"],
                    r["discount_type"],
                    r["discount_value"],
                    r["valid_from"],
                    r["valid_until"],
                )
                for r in rows
            ],
        )
        summary = db.execute("""SELECT count(*),sum(code!=''),sum(start!=''),sum(finish!=''),sum(finish!='' and finish<dt),
            sum(kind='free_shipping'),sum(kind='fixed'),sum(kind='percent') FROM daily""").fetchone()
        check(
            summary
            == tuple(
                result["all"][k]
                for k in [
                    "rows",
                    "coded",
                    "start",
                    "end",
                    "past",
                    "free_shipping",
                    "fixed",
                    "percent",
                ]
            )
        )
        grouped = db.execute(
            "SELECT count(*) FROM (SELECT DISTINCT site,code FROM daily WHERE code!='')"
        ).fetchone()[0]
        check(grouped == result["coded_first"]["rows"])
        db.execute("CREATE INDEX link ON daily(site,code,dt)")
        same = db.execute("""SELECT count(*),sum(a.kind!=b.kind OR a.amt!=b.amt),
            sum(a.kind!=b.kind OR a.amt!=b.amt OR a.finish!=b.finish OR a.start!=b.start)
            FROM daily a JOIN daily b ON a.site=b.site AND a.code=b.code AND b.dt=date(a.dt,'+1 day') WHERE a.code!=''""").fetchone()
        check(
            same
            == tuple(
                result["changes"][k]
                for k in ["same_code", "numeric_change", "numeric_or_dates"]
            )
        )


def ingest(file, version):
    stats = "analytics/daily_stats.csv"
    with ZipFile(file) as archive:
        names = sorted(
            k
            for k in archive.namelist()
            if re.fullmatch(r"history/promo_\d{4}-\d\d-\d\d\.csv", k)
        )
        check(
            1 <= len(names) <= 100
            and len(set(names)) == len(names)
            and archive.namelist().count(stats) == 1
        )
        h = hashlib.sha256()
        content = {}
        for name in [*names, stats]:
            check(archive.getinfo(name).file_size <= 2 << 20)
            raw = archive.read(name)
            h.update(name.encode() + b"\0" + raw + b"\0")
            content[name] = raw
        check(h.hexdigest() == DIGESTS[version])
    daily = list(csv.DictReader(io.StringIO(content[stats].decode())))
    rows = []
    no_rows = []
    file_dates = set()
    for f in names:
        d = f[-14:-4]
        check(day(d))
        file_dates.add(d)
        source = csv.DictReader(io.StringIO(content[f].decode()))
        check(source.fieldnames == COLUMNS)
        subset = list(source)
        check(all(r["collect_date"] == d for r in subset))
        if not subset:
            no_rows.append(d)
        rows.extend(subset)
    observed = Counter(r["collect_date"] for r in rows)
    analytics = {r["date"]: r for r in daily}
    for d in observed:
        check(int(analytics[d]["total_promos"]) == observed[d])
    result = analyze([parse(r) for r in rows])
    verify_sql(rows, result)
    lo, hi = day(min(file_dates)), day(max(file_dates))
    missing = [
        (lo + ONE_DAY * i).isoformat()
        for i in range((hi - lo).days + 1)
        if (lo + ONE_DAY * i).isoformat() not in file_dates
    ]
    result["source"] = {
        "sha256": h.hexdigest(),
        "files": len(names),
        "first": lo.isoformat(),
        "last": hi.isoformat(),
        "empty": no_rows,
        "missing": missing,
        "days": len(observed),
        "sites": len(result["by_site"]),
        "stats_overlap": sum(d in analytics for d in observed),
        "stats_without_csv_rows": sum(
            lo.isoformat() <= d <= hi.isoformat()
            and d not in observed
            and int(v["total_promos"]) > 0
            for d, v in analytics.items()
        ),
    }
    return result


def run(files):
    return {str(v): ingest(p, v) for v, p in zip(DIGESTS, files, strict=True)}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archives", nargs=2, type=Path, metavar="ZIP")
    check(run(cli.parse_args().archives) == json.loads(OUT.read_bytes()))
    print("Both historical CSV releases and aggregate counts verified")
