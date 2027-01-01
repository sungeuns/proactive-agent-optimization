"""Offline, one hypothetical weekly reminder fitted to pre-period purchase minutes."""

import argparse
import gzip
import hashlib
import io
import json
import math
import re
import struct
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime
from xml.etree import ElementTree as xml
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from optional import coupons, retail

OUT = coupons.ROOT / "results/evening-retail.json"
DAY = 1440
WEEK = 7 * DAY
TRAIN = 24
TEST = 26
GROCERY = date(2017, 1, 1)
UK = date(2010, 12, 5)
DIGESTS = {"grocery": coupons.HASHES["transactions.rds"], "uk": retail.SHA256}
# Sunday 18:00 inclusive to next Sunday 18:00 exclusive. Times in local minutes.
SLOTS = tuple(t for t in range(0, WEEK, 60) if 7 <= (18 + t // 60) % 24 <= 21)
ALL = range(len(SLOTS))
EVENING = tuple(i for i, t in enumerate(SLOTS) if (t // 60 + 18) % 24 == 19)
DEFAULT = (120, 1560)
NAMES = (
    "release",
    "last",
    "expiry",
    "sixth",
    "pooled",
    "peers",
    "own",
    "shared_all",
    "own_all",
    "control",
)


def check(ok):
    if not ok:
        raise ValueError("Unexpected weekly retail observation")


def verified(path, key):
    blob = path.read_bytes()
    check(hashlib.sha256(blob).hexdigest() == DIGESTS[key])
    return blob


def grocery_rows():
    """Extract only six columns of the pinned gzip/XDR snapshot. Not a general R reader."""
    data = gzip.decompress(verified(coupons.FOLDER / "transactions.rds", "grocery"))
    n = 1469307
    check(data[:2] == b"X\n" and struct.unpack_from(">ii", data, 23) == (787, 11))
    # In this immutable image the first four columns are variable-width strings.
    offsets = (31, 16989335, 33426102, 61342942, 82887037)
    fields = struct.Struct(">ii")

    def strings(i):
        pos = offsets[i]
        check(fields.unpack_from(data, pos) == (16, n))
        pos += 8
        for _ in range(n):
            tag, size = fields.unpack_from(data, pos)
            check(tag & 255 == 9 and size > 0)
            pos += 8
            yield data[pos : pos + size]
            pos += size
        check(pos == offsets[i + 1])

    def numbers(i):
        pos = (
            offsets[-1] + i * (8 + 8 * n)
            if i <= 4
            else offsets[-1] + 5 * (8 + 8 * n) + 8 + 4 * n
        )
        check(fields.unpack_from(data, pos) == (14 if i <= 4 else 782, n))
        view = memoryview(data)[pos + 8 : pos + 8 + n * 8]
        return (v for (v,) in struct.iter_unpack(">d", view))

    info = data[-500:]
    check(b"America/New_York" in info and b"POSIXct" in info)
    keys = b"household_id store_id basket_id product_id quantity sales_value retail_disc coupon_disc coupon_match_disc week transaction_timestamp".split()
    positions = [info.index(k) for k in keys]
    check(positions == sorted(positions))
    # The timestamp follows five numeric vectors and one integer week column.
    return zip(
        strings(0),
        strings(2),
        numbers(0),
        numbers(1),
        numbers(3),
        numbers(6),
        strict=True,
    )


def grocery():
    groups = {}
    counts = Counter()
    for h, basket, qty, sales, coupon, stamp in grocery_rows():
        counts["rows"] += 1
        if not (qty > 0 and sales > 0):
            counts["nonpositive"] += 1
            continue
        check(math.isfinite(stamp))
        minute = int(stamp) // 60
        previous = groups.get(basket)
        check(not previous or previous[:2] == (h, minute))
        groups[basket] = (h, minute, bool(coupon > 0 or (previous and previous[2])))
    zone = ZoneInfo("America/New_York")
    rows = []
    for h, minute, discount in groups.values():
        t = datetime.fromtimestamp(minute * 60, tz=zone)
        rows.append((h, t.toordinal() * DAY + t.hour * 60 + t.minute, discount))
    return rows, counts


def uk_rows():
    """Read the pinned spreadsheet's shared strings and eight UCI fields."""
    with ZipFile(io.BytesIO(verified(retail.ARCHIVE, "uk"))) as outer:
        book = outer.read("Online Retail.xlsx")
    with ZipFile(io.BytesIO(book)) as z:
        labels = [
            "".join(si.itertext())
            for si in xml.fromstring(z.read("xl/sharedStrings.xml"))
        ]
        with z.open("xl/worksheets/sheet1.xml") as sheet:
            for _, node in xml.iterparse(sheet):
                if not node.tag.endswith("}row"):
                    continue
                row = {}
                for cell in node:
                    key = cell.get("r")[0]
                    val = cell.findtext("{*}v")
                    if val is None:
                        continue
                    row[key] = labels[int(val)] if cell.get("t") == "s" else val
                if node.get("r") == "1":
                    check(
                        [row[k] for k in "ABCDEFGH"]
                        == [
                            "InvoiceNo",
                            "StockCode",
                            "Description",
                            "Quantity",
                            "InvoiceDate",
                            "UnitPrice",
                            "CustomerID",
                            "Country",
                        ]
                    )
                else:
                    yield row
                node.clear()


def uk():
    groups = {}
    bad = set()
    counts = Counter()
    baseline = date(1899, 12, 30).toordinal() * DAY
    # Reject inconsistent records if removing them might alter pre-period fitting
    # with the help of a post-period discrepancy (any of the seven calendars).
    splits = [(UK.toordinal() + day) * DAY + 18 * 60 + TRAIN * WEEK for day in range(7)]
    for row in uk_rows():
        counts["rows"] += 1
        if (
            row["A"].upper().startswith("C")
            or int(row["D"]) <= 0
            or float(row["F"]) <= 0
        ):
            counts["nonpositive_or_cancel"] += 1
        elif not re.fullmatch("[0-9]{5}[A-Za-z]*", row["B"]):
            counts["other_code"] += 1
        elif row["H"] != "United Kingdom":
            counts["outside_uk"] += 1
        elif not row.get("G"):
            counts["missing_customer"] += 1
        else:
            key = row["A"]
            obs = (row["G"], baseline + round(float(row["E"]) * DAY), False)
            if groups.setdefault(key, obs) != obs:
                check(
                    all(
                        (groups[key][1] < split) == (obs[1] < split) for split in splits
                    )
                )
                bad.add(key)
    counts["inconsistent_invoices"] = len(bad)
    return [v for k, v in groups.items() if k not in bad], counts


def eligible(minute, window=DEFAULT):
    """Bit per alarm slot before a purchase by [low,high) local minutes."""
    low, high = window
    return (1 << bisect_right(SLOTS, minute - low)) - (
        1 << bisect_right(SLOTS, minute - high)
    )


def weeks(rows, anchor):
    start = anchor.toordinal() * DAY + 18 * 60
    logs = defaultdict(lambda: defaultdict(list))
    for h, t, discount in rows:
        week, minute = divmod(t - start, WEEK)
        if 0 <= week < TRAIN + TEST:
            logs[h][week].append((minute, discount))
    return logs


def target(baskets, mode="first"):
    times = [minute for minute, discount in baskets if mode != "coupon" or discount]
    if not times:
        return None
    if mode == "any":
        m = 0
        for minute in times:
            m |= eligible(minute)
        return m
    window = {"narrow": (120, 480), "durable": (120, WEEK)}.get(mode, DEFAULT)
    return eligible(min(times), window)


def slots(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask -= low


def bucket(n):
    return next(
        k
        for cap, k in [(4, "01_04"), (12, "05_12"), (18, "13_18"), (24, "19_24")]
        if n <= cap
    )


def train(logs, mode="first"):
    counts = {}
    groups = defaultdict(list)
    common = Counter()
    peers = defaultdict(Counter)
    for h, log in logs.items():
        masks = [target(log[w], mode) for w in range(TRAIN) if w in log]
        if not masks:
            continue
        freq = bucket(len(masks))
        groups[freq].append(h)
        counts[h] = Counter(i for mask in masks if mask for i in slots(mask))
        common.update(counts[h])
        peers[freq].update(counts[h])
    chosen = {}
    for freq, ids in groups.items():
        ids.sort()
        pop = peers[freq]

        def choose(opts, personal, pop=pop):
            return max(opts, key=lambda i: (personal[i], pop[i], common[i], -i))

        for h in ids:
            own = counts[h]
            chosen[h] = (
                freq,
                dict(
                    zip(
                        NAMES,
                        (
                            0,
                            EVENING[-1],
                            SLOTS.index(WEEK - 180),
                            EVENING[5],
                            max(EVENING, key=common.__getitem__),
                            choose(EVENING, pop),
                            choose(EVENING, own),
                            max(ALL, key=common.__getitem__),
                            choose(ALL, own),
                            None,
                        ),
                        strict=True,
                    )
                ),
            )
        # Rotate assigned slots within each frequency band, keeping all slot totals.
        for h, other in zip(ids, ids[1:] + ids[:1], strict=True):
            chosen[h][1]["control"] = chosen[other][1]["own"]
    return chosen


PAIRS = (
    ("own", "pooled"),
    ("own", "peers"),
    ("own", "control"),
    ("own_all", "shared_all"),
    ("own", "own_all"),
)
EVENING_MASK = sum(1 << i for i in EVENING)


def score(logs, choices, mode="first", start=TRAIN, end=TRAIN + TEST, group=None):
    hits = Counter(dict.fromkeys(NAMES, 0))
    summary = Counter(
        dict.fromkeys(
            [
                "observed",
                "possible_all",
                "possible_evening",
                "uniform_all_numerator",
                "uniform_evening_numerator",
            ],
            0,
        )
    )
    retrospect = Counter()
    pairs = {
        a + "-" + b: dict.fromkeys(["gain", "loss", "better", "worse"], 0)
        for a, b in PAIRS
    }
    for h, (freq, policy) in choices.items():
        if group and group != freq:
            continue
        summary["users"] += 1
        summary["checks"] += end - start
        personal = Counter()
        for w in range(start, end):
            mask = target(logs[h].get(w, ()), mode)
            if mask is None:
                continue
            summary["observed"] += 1
            summary["possible_all"] += bool(mask)
            summary["possible_evening"] += bool(mask & EVENING_MASK)
            summary["uniform_all_numerator"] += mask.bit_count()
            summary["uniform_evening_numerator"] += (mask & EVENING_MASK).bit_count()
            retrospect.update(slots(mask))
            outcome = {name: bool(mask & (1 << i)) for name, i in policy.items()}
            personal.update(outcome)
            hits.update(outcome)
            for a, b in PAIRS:
                diff = outcome[a] - outcome[b]
                if diff:
                    pairs[a + "-" + b]["gain" if diff > 0 else "loss"] += 1
        for a, b in PAIRS:
            diff = personal[a] - personal[b]
            if diff:
                pairs[a + "-" + b]["better" if diff > 0 else "worse"] += 1
    summary["oracle_one_evening"] = max(retrospect[i] for i in EVENING)
    summary["oracle_one_all"] = max(retrospect[i] for i in ALL)
    return {**summary, "hits": dict(hits), "paired": pairs}


def analyze(rows, anchor):
    logs = weeks(rows, anchor)
    choices = train(logs)
    one = next(iter(choices.values()))[1]

    def label(i):
        d, h = divmod(SLOTS[i] // 60 + 18, 24)
        return f"{(anchor.weekday() + d) % 7 + 1}/{h:02d}"

    out = {
        "start": anchor.isoformat(),
        "slots": {
            key: label(one[key])
            for key in ["pooled", "shared_all", "release", "sixth", "last", "expiry"]
        },
        "own_distribution": dict(Counter(label(p["own"]) for _, p in choices.values())),
        "all": score(logs, choices),
        "early": score(logs, choices, end=TRAIN + 13),
        "late": score(logs, choices, start=TRAIN + 13),
        "frequency": {
            key: score(logs, choices, group=key)
            for key in sorted({freq for freq, _ in choices.values()})
        },
        "sensitivity": {
            key: score(logs, choices, key) for key in ["any", "narrow", "durable"]
        },
    }
    if anchor == GROCERY:
        out["sensitivity"]["coupon"] = score(logs, choices, "coupon")
    # Secondary, exploratory comparisons. Each calendar fitted separately.
    out["calendar"] = {}
    for offset in range(1, 7):
        shifted = date.fromordinal(anchor.toordinal() + offset)
        other = weeks(rows, shifted)
        out["calendar"][shifted.isoformat()] = score(other, train(other))
    out["refit"] = {k: score(logs, train(logs, k), k) for k in out["sensitivity"]}
    return out


def rebuild():
    out = {}
    for name, reader, anchor in [("grocery", grocery, GROCERY), ("uk", uk, UK)]:
        rows, counts = reader()
        out[name] = {
            "sha256": DIGESTS[name],
            "processing": dict(counts),
            "baskets": len(rows),
            "discount_baskets": sum(d for _, _, d in rows),
            "users": len({h for h, _, _ in rows}),
            **analyze(rows, anchor),
        }
        print(name, out[name]["all"], flush=True)
    return out


def validate(result):
    check(set(result) == set(DIGESTS))
    for key, case in result.items():
        check(case["sha256"] == DIGESTS[key])
        overall = case["all"]
        check(overall["users"] == sum(case["own_distribution"].values()))
        check(len(case["calendar"]) == 6)
        for part in [
            overall,
            case["early"],
            case["late"],
            *case["frequency"].values(),
            *case["calendar"].values(),
            *case["sensitivity"].values(),
            *case["refit"].values(),
        ]:
            n = 13 if part is case["early"] or part is case["late"] else TEST
            check(part["checks"] == part["users"] * n)
            check(
                0
                <= part["possible_evening"]
                <= part["possible_all"]
                <= part["observed"]
                <= part["checks"]
            )
            for label, width in (("evening", len(EVENING)), ("all", len(ALL))):
                check(
                    part["possible_" + label]
                    <= part["uniform_" + label + "_numerator"]
                    <= width * part["oracle_one_" + label]
                )
                check(part["oracle_one_" + label] <= part["possible_" + label])
            hits = part["hits"]
            check(set(hits) == set(NAMES))
            for name, value in hits.items():
                general = name in {"release", "expiry", "shared_all", "own_all"}
                check(
                    0
                    <= value
                    <= part["possible_all" if general else "possible_evening"]
                )
                if name in {
                    "release",
                    "expiry",
                    "shared_all",
                    "last",
                    "sixth",
                    "pooled",
                }:
                    check(
                        value
                        <= part["oracle_one_all" if general else "oracle_one_evening"]
                    )
            for a, b in PAIRS:
                pair = part["paired"][a + "-" + b]
                check(pair["gain"] - pair["loss"] == hits[a] - hits[b])
                check(0 <= pair["gain"] <= hits[a] and 0 <= pair["loss"] <= hits[b])
                check(pair["better"] + pair["worse"] <= part["users"])
        for parts in [[case["early"], case["late"]], list(case["frequency"].values())]:
            for name in [
                "observed",
                "checks",
                "possible_all",
                "possible_evening",
                "uniform_evening_numerator",
                "uniform_all_numerator",
            ]:
                check(sum(p[name] for p in parts) == overall[name])
            for name, value in overall["hits"].items():
                check(sum(p["hits"][name] for p in parts) == value)
        for name, part in case["refit"].items():
            for field in ["checks", "observed", "possible_evening", "possible_all"]:
                check(part[field] == case["sensitivity"][name][field])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--rebuild", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = p.parse_args()
    result = rebuild() if args.rebuild or args.replay else json.loads(OUT.read_text())
    validate(result)
    if args.rebuild:
        OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if args.replay:
        check(result == json.loads(OUT.read_text()))
