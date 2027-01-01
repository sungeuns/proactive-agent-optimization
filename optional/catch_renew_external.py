"""Replay local CC0 Australian archive prefixes. No live retail calls or downloads."""

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from . import catch_renew_cadence as cadence
from . import catch_renew_prompt as prompt

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "artifacts/renew-external"
MANIFEST = ROOT / "results/measured/catch-renew-external-inputs.json"
OUTPUT = MANIFEST.with_name("catch-renew-external.json")
PLAN = ROOT / "research/catch-renew-external-plan.ko.md"
PLAN_SHA = "0f3f9ed625905c2f65980e9a787a5dded0e38bf19a44ba4db9f4ccc0afe25379"
INPUT_SHA = "7edb2ac8ec3c261128af7e12785da8b9219a0f894e171d348e4b4ea86c991616"
RESULT_SHA = "40615635f084cb45e90c8a83c7309199913acbc0a62983413c4d9e7636bfc7b7"
SITE = "https://pub.libre.net.au/datasets/woolworths-raw-prices/"
FOLLOW = PLAN.with_name("catch-renew-external-holdout-plan.ko.md")
FOLLOW_SHA = "e65b17f78b5b26cb4a6abe2b56497e22af88fe31d27eb55d374f8e87c9ac290c"
FROZEN = "6355a3b24ea5e39ea0da38afdf86cc66c708beb342ffd4b0847281a5ccac46c4"
COLES = "https://pub.libre.net.au/datasets/coles-raw-prices/"
RANGE = 524288
DATES = tuple(
    (date(2024, 3, 11) + timedelta(days=2 * i)).isoformat() for i in range(28)
)
GROUPS = {"initial": (DATES[:6], 0), "extension": (DATES[6:], 1002)}
LATER = tuple(
    (date(2024, 5, 15) + timedelta(days=2 * i)).isoformat() for i in range(22)
)
SECONDS = (
    0,
    0,
    0,
    0,
    0,
    11,
    11,
    8,
    9,
    11,
    11,
    11,
    11,
    11,
    11,
    11,
    11,
    11,
    12,
    12,
    12,
    2,
)
SCHEDULE = {
    day: f"{day}T05:00:{second:02d}+10:00"
    for day, second in zip(LATER, SECONDS, strict=True)
}
GROUPS["holdout"] = (LATER, 0)
check, encode = prompt.check, prompt.encode


def sha(data):
    return hashlib.sha256(data).hexdigest()


def classify(row):
    """Return mutually exclusive classes. No price imputation or cross-store joins."""
    value = row["price"]
    stock = row["inStoreAvailabilityInfo"]
    if row["isAvailable"] is not True or (
        stock is not None and stock.get("status") != "IN_STOCK"
    ):
        return "unavailable"
    if type(value) is not int or value <= 0:
        return "invalid"
    if row["multiBuyPriceInfo"] is not None or row["memberPriceInfo"] is not None:
        return "conditional"
    promo, prior = row["promotionInfo"], row["wasPrice"]
    if promo is None and prior is None:
        return "normal"
    if isinstance(promo, dict):
        if promo.get("type") == "LOW_PRICE" and prior is None:
            return "low"
        if promo.get("type") == "SPECIAL" and isinstance(prior, str):
            before = re.fullmatch(r"Was \$(\d+)\.(\d\d)", prior)
            if before and 100 * int(before[1]) + int(before[2]) > value:
                return "discount"
    return "other"


def parse(lines, store):
    """Price batches can be interleaved. Keep all complete rows for the first store."""
    seen, prices, low = set(), {}, {}
    audit = Counter()
    first = last = None
    at_boundary = False
    for line in lines:
        row = json.loads(line)
        at_boundary = row["store"] != store
        if at_boundary:
            check(bool(seen))
            continue
        key = row["productId"]
        stamp = row["timestamp"]
        check(type(key) is str and bool(key) and type(stamp) is int and stamp > 0)
        first = min(first or stamp, stamp)
        last = max(last or stamp, stamp)
        if key in seen:
            audit["duplicates"] += 1
            prices.pop(key, None)
            low.pop(key, None)
            continue
        seen.add(key)
        kind = classify(row)
        audit[kind] += 1
        if kind == "normal":
            prices[key] = -row["price"]
        elif kind == "discount":
            prices[key] = row["price"]
        elif kind == "low":
            low[key] = -row["price"]
    check(at_boundary)
    return (
        prices,
        low,
        {
            "start": first,
            "end": last,
            "rows": sum(audit.values()),
            "classes": dict(audit),
            "used": len(prices),
            "extra": len(low),
        },
    )


def cents(amount):
    if type(amount) not in (int, Decimal):
        return None
    scaled = amount * 100
    return int(scaled) if scaled >= 0 and scaled == int(scaled) else None


def classify_coles(row):
    pricing = row.get("pricing") or {}
    unit = pricing.get("unit") or {}
    limits = row.get("restrictions") or {}
    if (
        row.get("availability") is not True
        or row.get("availabilityType") != "InStoreAndOnline"
    ):
        return "unavailable", 0
    if (
        unit.get("isWeighted") is not False
        or unit.get("quantity") != 1
        or pricing.get("onlineSpecial") is not False
        or any(
            pricing.get(k) is not None
            for k in ("multiBuyPromotion", "memberPriceInfo", "memberPrice")
        )
        or any(
            limits.get(k) is not False
            for k in (
                "liquorAgeRestrictionFlag",
                "tobaccoAgeRestrictionFlag",
                "restrictedByOrganisation",
            )
        )
    ):
        return "conditional", 0
    price = cents(pricing.get("now"))
    was = cents(pricing.get("was"))
    if not price or was is None:
        return "invalid", 0
    promo = pricing.get("promotionType")
    if was == 0 and promo is None:
        return "normal", -price
    if was == 0 and promo == "EVERYDAY":
        return "low", -price
    if was > price and promo == "SPECIAL":
        return "discount", price
    return "other", 0


def parse_coles(lines, day):
    prices, low, seen = {}, {}, set()
    audit = Counter()
    tail = "empty"
    for line in lines:
        row = json.loads(line, parse_float=Decimal)
        if row["store"] != 0:
            tail = "other"
            continue
        tail = "target"
        item, size = row.get("id"), row.get("size")
        if (
            type(item) is not int
            or item <= 0
            or not isinstance(size, str)
            or not size.strip()
        ):
            audit["invalid"] += 1
            continue
        key = (item, size)
        if key in seen:
            audit["duplicates"] += 1
            prices.pop(key, None)
            low.pop(key, None)
            continue
        seen.add(key)
        kind, value = classify_coles(row)
        audit[kind] += 1
        if value:
            (low if kind == "low" else prices)[key] = value
    stamp = int(datetime.fromisoformat(SCHEDULE[day]).timestamp())
    return (
        prices,
        low,
        {
            "start": stamp,
            "end": stamp,
            "classes": dict(audit),
            "rows": sum(audit.values()),
            "used": len(prices),
            "extra": len(low),
            "tail": tail,
        },
    )


def source(day):
    if day in SCHEDULE:
        return COLES + SCHEDULE[day].replace(":", "%3A").replace(
            "+", "%2B"
        ) + ".jsonl.zst", "coles-" + day + ".zst.part"
    return SITE + day + ".jsonl.zst", day + ".zst.part"


def plate(day, store):
    # Python 3.14 only for decoding. Offline verification has no compression dependency.
    from compression import zstd

    url, name = source(day)
    blob = (DATA / name).read_bytes()
    check(len(blob) == (13 if day == "2024-05-21" else RANGE))
    boundary = 48 * 1024 * 1024
    raw = zstd.ZstdDecompressor().decompress(blob, max_length=boundary)
    check(len(raw) < boundary)
    lines = raw.split(b"\n")[:-1]
    prices, low, record = (
        parse_coles(lines, day) if day in SCHEDULE else parse(lines, store)
    )
    return (
        prices,
        low,
        dict(day=day, sha256=sha(blob), url=url, file=name, length=len(blob), **record),
    )


def sources():
    raw = Path(__file__).read_bytes()
    for key in (b"INPUT_SHA", b"RESULT_SHA"):
        raw, n = re.subn(
            rb"^" + key + rb' = "[^"]+"$', key + b' = ""', raw, flags=re.MULTILINE
        )
        check(n == 1)
    return {
        "external": sha(raw),
        "cadence": sha(Path(cadence.__file__).read_bytes()),
        "prompt": sha(Path(prompt.__file__).read_bytes()),
    }


def replay_series(panels, stamps):
    check(len(panels) == len(stamps))
    active = {}
    paths = {}
    count = 0
    for index, rows in enumerate(panels):
        active, signals = prompt.emit(active, rows, index)
        count += len(signals)
        for key, (start, values, events) in paths.items():
            if values[-1]:
                values.append(rows.get(key, 0))
                if key in signals and signals[key] > start:
                    events.append(index - start)
        for key, v in rows.items():
            if v > 0 and key not in paths:
                paths[key] = (index, [v], [])
    periodic = cadence.summarize(values for _, values, _ in paths.values())
    signal = prompt.summarize(paths.values(), count, prompt.arrivals(stamps))
    return {"periodic": periodic, "signal": signal}


def replay():
    check(sha(PLAN.read_bytes()) == PLAN_SHA and sha(FOLLOW.read_bytes()) == FOLLOW_SHA)
    manifest = {
        "sources": sources(),
        "holdout_plan": FOLLOW_SHA,
        "license": "CC0",
        "accessed": "2026-12-29",
        "bytes": [0, RANGE - 1],
        "plan": PLAN_SHA,
        "files": [],
    }
    groups = {}
    for group, (days, store) in GROUPS.items():
        entries = [plate(day, store) for day in days]
        stamps = [rec["end"] * 1000 for _, _, rec in entries]
        manifest["files"].extend(rec for _, _, rec in entries)
        groups[group] = {
            "strict": replay_series([prices for prices, _, _ in entries], stamps),
            "include_low": replay_series(
                [prices | low for prices, low, _ in entries], stamps
            ),
        }
    result = {"inputs": sha(encode(manifest)), "plan": PLAN_SHA, "groups": groups}
    return verify(manifest, result)


def verify(manifest, result):
    check(sha(PLAN.read_bytes()) == PLAN_SHA and sha(FOLLOW.read_bytes()) == FOLLOW_SHA)
    check(
        manifest.keys()
        == {"holdout_plan", "license", "accessed", "bytes", "plan", "files", "sources"}
    )
    check(manifest["sources"] == sources())
    check(
        (manifest["holdout_plan"], manifest["license"], manifest["accessed"])
        == (FOLLOW_SHA, "CC0", "2026-12-29")
    )
    check(manifest["bytes"] == [0, RANGE - 1] and manifest["plan"] == PLAN_SHA)
    check(
        result.keys() == {"inputs", "plan", "groups"}
        and result["inputs"] == sha(encode(manifest))
        and result["plan"] == PLAN_SHA
    )
    check(result["groups"].keys() == GROUPS.keys())
    check(
        sha(encode({k: v for k, v in result["groups"].items() if k != "holdout"}))
        == FROZEN
    )
    files = manifest["files"]
    check([row["day"] for row in files] == list(DATES + LATER))
    previous = 0
    for rec in files:
        day = rec["day"]
        check((rec["url"], rec["file"]) == source(day))
        check(rec["length"] == (13 if day == "2024-05-21" else RANGE))
        if day in SCHEDULE:
            check(rec["tail"] in ("empty", "other", "target"))
            check(
                rec["end"]
                == rec["start"]
                == int(datetime.fromisoformat(SCHEDULE[day]).timestamp())
            )
        check(
            rec.keys()
            == {
                "day",
                "sha256",
                "start",
                "end",
                "rows",
                "classes",
                "used",
                "extra",
                "url",
                "file",
                "length",
            }
            | ({"tail"} if day in SCHEDULE else set())
        )
        check(re.fullmatch("[a-f0-9]{64}", rec["sha256"]) is not None)
        check(previous < rec["start"] <= rec["end"])
        previous = rec["end"]
        counts = Counter(rec["classes"])
        check(
            set(counts)
            <= {
                "unavailable",
                "invalid",
                "duplicates",
                "discount",
                "normal",
                "low",
                "conditional",
                "other",
            }
        )
        check(all(type(v) is int and v > 0 for v in counts.values()))
        check(sum(counts.values()) == rec["rows"])
        check(0 <= rec["used"] <= counts["normal"] + counts["discount"])
        check(0 <= rec["extra"] <= counts["low"])
        check(
            counts["normal"]
            + counts["discount"]
            + counts["low"]
            - rec["used"]
            - rec["extra"]
            <= counts["duplicates"]
        )
    for name, (days, _) in GROUPS.items():
        group = result["groups"][name]
        check(group.keys() == {"strict", "include_low"})
        for policy, study in group.items():
            check(study.keys() == {"periodic", "signal"})
            n = sum(
                row["used"] + (row["extra"] if policy == "include_low" else 0)
                for row in files
                if row["day"] in days
            )
            cadence.validate(study["periodic"], n)
            prompt.validate(study["signal"], study["periodic"], n)
    return manifest, result


def read():
    docs = []
    for path, pin in ((MANIFEST, INPUT_SHA), (OUTPUT, RESULT_SHA)):
        raw = path.read_bytes()
        check(sha(raw) == pin)
        doc = json.loads(raw)
        check(encode(doc) == raw)
        docs.append(doc)
    return verify(*docs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        check(encode(saved) == encode(replay()))
    for name, group in saved[1]["groups"].items():
        for mode, stats in group.items():
            print(name, mode, stats["periodic"]["stats"])
