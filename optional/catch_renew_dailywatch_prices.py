"""Hong Kong Consumer Council Online Price Watch, via DATA.GOV.HK. No network calls."""

import csv
import gzip
import hashlib
import io
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "artifacts/ow-dailywatch/hk"
FILE = ROOT / "results/measured/catch-renew-dailywatch-prices.json.gz"
SOURCE = "Online Price Watch, Consumer Council, via DATA.GOV.HK. Original data rights belong to the Consumer Council and the Government of the Hong Kong SAR as applicable. Independent analysis, no endorsement."
SITE = "https://data.gov.hk/en-data/dataset/cc-pricewatch-pricewatch"
CSV = "https://online-price-watch.consumer.org.hk/opw/opendata/pricewatch_en.csv"
BASE = "https://app.data.gov.hk/v1/historical-archive/get-file"
PINS = {
    "202409": "693a11bff1768e4d5e56532db6245fa2e7e16d5896cff39eadb053018a8a8509",
    "202410": "4a4ae55056d2bb80ebdd89f61382e76e6f869cf5864678bd84e83fd32a754ff5",
    "202411": "6cc37c19fff64a1d2a37bd7fafaf698878d293e1449640543745b7830b129618",
    "202509": "27a5a1c84d04bcd7121a5c3ee22a6771d1da3a640ebbdeb0e658c542f6596a93",
    "202510": "108c901f12f43689981e62c4e0c1a0c63d182f95cbb3a7065ed57816d0fddac9",
    "202511": "8bb4e87689620e5e81c5bfc9d86073bfee7fdc9ba41e9703c1462c2d10b8ae24",
    "202609": "e7db36c9d4eda3aa21b67a2b7a8bc77b4dbc9c974e8f2d35ec0cbfe208765d38",
    "202610": "6cc804f9679790efea389109b7b57b7c8096e578c681134c376094f1a82c00b1",
    "202611": "af4d1beafb8c97f61e603cfbddb76b3ce364fda4fdac45865908d0cad84bcb7f",
}
ARCHIVE = "5cf9826b20d9d7222aa227d442f3e942b679708eadfc15989533245f6a864c1f"
HEADER = [
    "Category 1",
    "Category 2",
    "Category 3",
    "Product Code",
    "Brand",
    "Product Name",
    "Supermarket Code",
    "Price",
    "Offers",
]
PRICE = r"(?:0|[1-9][0-9]{0,6})[.][0-9]{2}"
FIXED = re.compile(r"(?:Buy 2 item\(s\) for|Buy 2 at|2 [fF]or) \$(" + PRICE + r")")
OFF = re.compile(r"Buy 2 to save \$(" + PRICE + r")")


def need(ok):
    if not ok:
        raise ValueError("Unverified input")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def price(text):
    if not re.fullmatch(PRICE, text):
        return None
    n = int(text.replace(".", ""))
    return n or None


def offer(unit, text):
    """0 for no offer. Only literal, plausible two-unit totals and savings."""
    if text == "":
        return 0
    if match := FIXED.fullmatch(text):
        amount = price(match[1])
    elif match := OFF.fullmatch(text):
        saving = price(match[1])
        amount = unit * 2 - saving if saving else None
    else:
        return None
    return amount if amount and 0 < amount <= unit * 2 else None


def csv_days(folder, ym):
    path = folder / (ym + ".zip")
    raw = path.read_bytes()
    need(digest(raw) == PINS[ym])
    candidates = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(sum(x.file_size for x in z.infolist()) < 80000000)
        for full in z.namelist():
            suffix = full.split("/")[-1]
            if not suffix.endswith(".csv"):
                continue
            match = re.fullmatch(
                ym + r"([0-9]{2})-([0-9]{4})-pricewatch_en.csv", suffix
            )
            need(match)
            day = date(int(ym[:4]), int(ym[4:]), int(match[1]))
            need(int(match[2][:2]) < 24 and int(match[2][2:]) < 60)
            if (
                day not in candidates
                or full.split("/")[-1] > candidates[day].split("/")[-1]
            ):
                candidates[day] = full
        for day, full in sorted(candidates.items()):
            with z.open(full) as stream:
                rows = csv.reader(
                    io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""),
                    strict=True,
                )
                need(next(rows) == HEADER)
                yield day, rows


def daily(rows, counts):
    values = {}
    for row in rows:
        need(len(row) == 9)
        counts["rows"] += 1
        code, shop = row[3], row[6]
        if not code or not shop:
            counts["noKey"] += 1
            continue
        key = (shop, code)
        if key in values:
            counts["duplicates"] += 1
            values[key] = None
            continue
        n = price(row[7])
        if n is None:
            counts["noPrice"] += 1
            values[key] = None
            continue
        pair = offer(n, row[8])
        counts["otherOffer" if pair is None else "twoPrice" if pair else "noOffer"] += 1
        values[key] = (tuple(row[:3] + row[4:6]), n, pair)
    return values


def median_low(values):
    return sorted(values)[(len(values) - 1) // 2]


def cohort(folder, year):
    sep = Counter()
    training = defaultdict(dict)
    labels = {}
    days = []
    for day, rows in csv_days(folder, f"{year}09"):
        days.append(day.isoformat())
        for k, cell in daily(rows, sep).items():
            if cell is None:
                continue
            identity, n, _ = cell
            if k not in labels:
                labels[k] = identity
            if identity != labels[k]:
                labels[k] = None
            training[k][day] = n
    groups = defaultdict(list)
    for k, series in training.items():
        if len(series) >= 24 and labels[k] is not None:
            groups[(k[0], labels[k][0])].append(k)
    pairs = []
    skipped = odd = 0
    for group, codes in sorted(groups.items()):
        codes.sort()
        odd += len(codes) % 2
        for a, b in zip(codes[::2], codes[1::2]):
            ca, cb = training[a], training[b]
            overlap = ca.keys() & cb.keys()
            if len(overlap) < 20:
                skipped += 1
                continue
            reference = median_low([ca[d] * 2 + cb[d] for d in overlap])
            swapped = median_low([cb[d] * 2 + ca[d] for d in overlap])
            pairs.append((a, b, [a[0], reference, swapped, [None] * 61]))
    seen = []
    counts = Counter()
    for month in (10, 11):
        for day, rows in csv_days(folder, f"{year}{month}"):
            offset = (day - date(year, 10, 1)).days
            seen.append(day.isoformat())
            data = daily(rows, counts)
            for a, b, sample in pairs:
                if not data.get(a) or not data.get(b):
                    counts["pairMissing"] += 1
                    continue
                x, y = data[a], data[b]
                if x[0] != labels[a] or y[0] != labels[b]:
                    counts["pairIdentityChanged"] += 1
                    continue
                sample[3][offset] = [x[1], y[1], x[2], y[2]]
                counts["pairDays"] += 1
    return {
        "meta": {
            "year": year,
            "train": dict(sep),
            "test": dict(counts),
            "registered": len(pairs),
            "unpaired": odd,
            "insufficientOverlap": skipped,
            "groups": len(groups),
            "trainDates": days,
            "testDates": seen,
        },
        "pairs": [p for _, _, p in pairs],
    }


def extract(folder):
    return {
        "source": SOURCE,
        "url": SITE,
        "pins": PINS,
        "schema": [
            "chain",
            "septemberMedian2A1B",
            "septemberMedian1A2B",
            "octNov61DaysOrNull[A,B,pairA,pairB]; 0=no advertised offer; null=unresolved",
        ],
        "cohorts": [cohort(folder, y) for y in (2024, 2025, 2026)],
    }


def load():
    raw = FILE.read_bytes()
    need(digest(raw) == ARCHIVE)
    decoded = gzip.decompress(raw)
    data = json.loads(decoded)
    need(data["source"] == SOURCE and data["pins"] == PINS and data["url"] == SITE)
    need(encode(data) == decoded)
    return data


def audit(data):
    for block in data["cohorts"]:
        meta, pairs = block["meta"], block["pairs"]
        need(len(pairs) == meta["registered"])
        valid = 0
        for chain, aa, bb, days in pairs:
            need(chain and aa > 0 and bb > 0 and len(days) == 61)
            for cell in days:
                if cell is None:
                    continue
                valid += 1
                a, b, x, y = cell
                need(
                    a > 0
                    and b > 0
                    and (x is None or 0 <= x <= 2 * a)
                    and (y is None or 0 <= y <= 2 * b)
                )
        need(valid == meta["test"]["pairDays"])
        print(
            meta["year"],
            len(pairs),
            len(meta["trainDates"]),
            len(meta["testDates"]),
            meta["train"],
            meta["test"],
        )


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--capture"]:
        obj = extract(DATA)
        audit(obj)
        raw = gzip.compress(encode(obj), compresslevel=9, mtime=0)
        with FILE.open("xb") as handle:
            handle.write(raw)
        print(digest(raw))
    else:
        obj = load()
        audit(obj)
        if len(args) == 2 and args[0] == "--raw":
            need(extract(Path(args[1])) == obj)
            print("Daily observations match public archives.")
        else:
            need(not args)
