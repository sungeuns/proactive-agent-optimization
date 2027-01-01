"""Can a single public shipping fee represent a seller? Aggregate two pinned CSVs."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/rule-catalog.json"
FOLLOW = REPORT.with_name("rule-catalog-follow.json")
FLAT = REPORT.with_name("rule-catalog-flat.json")
COMPLETE = REPORT.with_name("rule-catalog-complete.json")
FILES = {
    "wish": (
        "summer-products-with-rating-and-performance_2020-08.csv",
        "ca6df583c252939b6210bcb983d299fc29d479f4fa6aa7a71bb887081e16130c",
        1236963,
    ),
    "ebay": (
        "ebay_fish_all_categories.csv",
        "43adfaaefdaca775796d3ae8779c9f067cfc86c26e1d6981c74ea283d6035775",
        172174992,
    ),
}
DOLLAR = r"(?:[0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+)\.[0-9]{2}"
CURRENCIES = {"wish": "EUR", "ebay": "$"}
SCOPES = ("seller", "base", "band", "price")
FORMATS = ("rows", "uniform", "threshold", "dictionary", "exceptions")


def demand(ok):
    if not ok:
        raise ValueError("Invalid historical shipping comparison")


@dataclass(frozen=True)
class Item:
    sku: str
    seller: str
    option: str
    price: int
    fee: int


def cents(text):
    return int(Decimal(text.replace(",", "")) * 100)


def wish_context(row):
    seller = row["merchant_id"]
    option = row["shipping_option_name"]
    express = row["shipping_is_express"]
    if (
        seller
        and option
        and express in ("0", "1")
        and row["currency_buyer"] == "EUR"
        and row["crawl_month"] == "2020-08"
    ):
        return seller, option + "|" + express
    return None


def wish(row):
    key = row["product_id"]
    context = wish_context(row)
    if not key or not context:
        return key, "context"
    if not all(
        re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", row[k])
        for k in ("price", "shipping_option_price")
    ):
        return key, "amount"
    if cents(row["price"]) <= 0:
        return key, "price"
    return key, Item(
        key,
        *context,
        cents(row["price"]),
        cents(row["shipping_option_price"]),
    )


def wish_rounded(row):
    amount = row["price"]
    if re.fullmatch(r"[0-9]{1,8}\.[0-9]{3,19}", amount):
        value = Decimal(amount)
        nearest = value.quantize(Decimal("0.01"))
        if abs(value - nearest) <= Decimal("1e-10"):
            row = row | {"price": str(nearest)}
    return wish(row)


def ebay_context(row):
    seller = re.fullmatch(r"([\w.\-]+) \(-?[0-9,]+\) [0-9.]+%", row["Seller Info"])
    source = row["Source"]
    if seller and source.startswith("from ") and source[5:].strip():
        return seller[1], source[5:]
    return None


def ebay(row):
    found = re.fullmatch(
        r"https://www.ebay.com/itm/([0-9]+)", row["Item URL"].partition("?")[0]
    )
    if not found:
        return "", "identifier"
    key = found[1]
    label = row["Shipping"]
    paid = re.fullmatch(r"\+\$(" + DOLLAR + r") shipping", label)
    if paid:
        fee = cents(paid[1])
    elif label == "Free International Shipping":
        fee = 0
    elif label.endswith(" estimate"):
        return key, "estimate"
    else:
        return key, "unpriced"
    price = re.fullmatch(r"\$(" + DOLLAR + r")", row["Price"])
    if not price or not cents(price[1]):
        return key, "price"
    context = ebay_context(row)
    if not context:
        return key, "context"
    return key, Item(key, *context, cents(price[1]), fee)


def collect(records, parser, context=None):
    """Any unknown or conflicting observation overrides a matching item."""
    by_id = {}
    excluded = set()
    conflict = set()
    incomplete = set()
    unassigned = 0
    rejected = Counter()
    accepted = rows = 0
    for record in records:
        rows += 1
        sku, x = parser(record)
        if isinstance(x, str):
            rejected[x] += 1
            if context:
                key = context(record)
                if key is None:
                    unassigned += 1
                else:
                    incomplete.add(key)
            if sku:
                excluded.add(sku)
            continue
        accepted += 1
        if by_id.setdefault(sku, x) != x:
            conflict.add(sku)
            incomplete.add((x.seller, x.option))
    valid = [
        x for code, x in by_id.items() if code not in excluded and code not in conflict
    ]
    if context:
        for code in (excluded | conflict).intersection(by_id):
            x = by_id[code]
            incomplete.add((x.seller, x.option))
        return [x for x in valid if (x.seller, x.option) not in incomplete], unassigned
    return valid, {
        "rows": rows,
        "accepted_rows": accepted,
        "rejected": dict(rejected),
        "unique_with_price": len(by_id),
        "also_unknown": len(excluded.intersection(by_id)),
        "conflicting_only": len(conflict - excluded),
        "items": len(valid),
        "sellers": len({r.seller for r in valid}),
        "free_items": sum(r.fee == 0 for r in valid),
    }


def read(source, path, *, rounded=False, complete=False):
    member, pin, size = FILES[source]
    with zipfile.ZipFile(path) as z:
        info = z.getinfo(member)
        demand(info.file_size == size)
        with z.open(info) as raw:
            digest = hashlib.sha256()
            for block in iter(lambda: raw.read(1 << 20), b""):
                digest.update(block)
            demand(digest.hexdigest() == pin)
        with (
            z.open(info) as raw,
            io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as data,
        ):
            parser = (wish_rounded if rounded else wish) if source == "wish" else ebay
            context = wish_context if source == "wish" else ebay_context
            return collect(csv.DictReader(data), parser, context if complete else None)


def groups(items, scope):
    demand(scope in SCOPES)
    cells = defaultdict(list)
    for x in items:
        key = (x.seller,)
        if scope != "seller":
            key += (x.option,)
        if scope == "band":
            key += (x.price // 500,)
        elif scope == "price":
            key += (x.price,)
        cells[key].append(x)
    return list(cells.values())


def threshold(g):
    """Return a compatible *description*, not a learned or published tariff."""
    prices = [x.price for x in g if not x.fee]
    paid = {x.fee for x in g if x.fee}
    if len(paid) != 1 or not prices:
        return None
    high = max(x.price for x in g if x.fee)
    if high >= min(prices):
        return None
    return [next(iter(paid)), min(prices)]


def best_fixed(g):
    """Fewest errors for a common fee, optionally free above one cutoff."""
    counts = Counter(x.fee for x in g)
    hit = max(counts.values())
    free = counts[0]
    above = 0
    paid = Counter()
    by_price = defaultdict(list)
    for x in g:
        by_price[x.price].append(x.fee)
    for price in sorted(by_price):
        for fee in by_price[price]:
            if fee:
                paid[fee] += 1
                above = max(above, paid[fee])
            else:
                free -= 1
        hit = max(hit, free + above)
    return len(g) - hit


def score(cells):
    multi = [g for g in cells if len(g) > 1]
    return {
        "groups": len(cells),
        "singleton": len(cells) - len(multi),
        "multi": len(multi),
        "multi_items": sum(map(len, multi)),
        "uniform": sum(len({x.fee for x in g}) == 1 for g in multi),
        "uniform_items": sum(len(g) for g in multi if len({x.fee for x in g}) == 1),
        "mixed_threshold": sum(threshold(g) is not None for g in multi),
        "min_errors": sum(
            len(g) - max(Counter(x.fee for x in g).values()) for g in multi
        ),
        "min_threshold_errors": sum(best_fixed(g) for g in multi),
    }


def predict(cells, strict=False):
    # Held-out fee is never available to its own predictor. Price and group are.
    tally = dict.fromkeys(("abstain", "exact", "too_low", "too_high"), 0)
    for g in cells:
        frequencies = Counter(x.fee for x in g)
        for fee, n in frequencies.items():
            remaining = frequencies.copy()
            remaining[fee] -= 1
            if remaining[fee] == 0:
                del remaining[fee]
            if not remaining or strict and (len(g) < 4 or len(remaining) != 1):
                tally["abstain"] += n
                continue
            guess = min(
                remaining, key=lambda candidate: (-remaining[candidate], candidate)
            )
            tally[
                "too_low" if guess < fee else "too_high" if guess > fee else "exact"
            ] += n
    return tally


def pack(g, kind):
    amounts = [x.fee for x in g]
    if kind == "rows":
        return amounts
    common = Counter(amounts)
    base = min(common, key=lambda k: (-common[k], k))
    if kind == "uniform":
        return base if len(common) == 1 else amounts
    if kind == "threshold":
        if len(common) == 1:
            return base
        tier = threshold(g)
        return {"t": tier} if tier else amounts
    if kind == "exceptions":
        return [base, [[i, x] for i, x in enumerate(amounts) if x != base]]
    demand(kind == "dictionary")
    fees = sorted(common)
    index = {v: i for i, v in enumerate(fees)}
    return [fees, [index[x] for x in amounts]]


def unpack(g, kind, data):
    if kind in ("rows", "threshold", "uniform"):
        if type(data) is int:
            return [data] * len(g)
        if isinstance(data, dict):
            paid, cut = data["t"]
            return [0 if x.price >= cut else paid for x in g]
        return data
    table, values = data
    if kind == "exceptions":
        out = [table] * len(g)
        for i, fee in values:
            out[i] = fee
        return out
    demand(kind == "dictionary")
    return [table[i] for i in values]


def orders(cells):
    for order in ("original", "id", "price"):
        yield (
            order,
            [
                g
                if order == "original"
                else sorted(
                    g, key=lambda x: x.sku if order == "id" else (x.price, x.sku)
                )
                for g in cells
            ],
        )


def sizes(cells):
    result = {}
    for order, groups in orders(cells):
        result[order] = {}
        for kind in FORMATS:
            packet = [pack(g, kind) for g in groups]
            wire = json.dumps(packet, separators=(",", ":")).encode("ascii")
            for g, part in zip(groups, json.loads(wire), strict=True):
                demand([x.fee for x in g] == unpack(g, kind, part))
            result[order][kind] = [
                len(wire),
                len(gzip.compress(wire, compresslevel=6, mtime=0)),
            ]
    return result


def flat_packets(cells):
    """The peers know the item partition. Count no delimiters for any arm."""
    rows = [x.fee for g in cells for x in g]
    shared = []
    for g in cells:
        if len(g) > 1 and all(x.fee == g[0].fee for x in g):
            shared.append(~g[0].fee)
        else:
            shared.extend(x.fee for x in g)
    runs = []
    for fee, block in groupby(rows):
        count = sum(1 for _ in block)
        if count == 1:
            runs.append(fee)
        else:
            runs.extend((~fee, count))
    return {"rows": rows, "shared": shared, "runs": runs}


def flat_decode(kind, packet, lengths):
    if kind == "rows":
        return packet
    stream = iter(packet)
    result = []
    if kind == "runs":
        for x in stream:
            result.extend([~x] * next(stream) if x < 0 else [x])
    else:
        demand(kind == "shared")
        for n in lengths:
            first = next(stream)
            if first < 0:
                result.extend([~first] * n)
            else:
                result.append(first)
                result.extend(next(stream) for _ in range(n - 1))
        demand(not list(stream))
    return result


def flat(source, path):
    rows, info = read(source, path)
    result = {"sample": info, "bytes": {}}
    for order, cells in orders(groups(rows, "base")):
        parts = flat_packets(cells)
        result["bytes"][order] = {}
        for kind, packet in parts.items():
            wire = json.dumps(packet, separators=(",", ":")).encode("ascii")
            demand(
                flat_decode(kind, json.loads(wire), map(len, cells)) == parts["rows"]
            )
            result["bytes"][order][kind] = [
                len(wire),
                len(gzip.compress(wire, compresslevel=6, mtime=0)),
            ]
    return result


def verify_flat(data):
    parent = verify(json.loads(REPORT.read_bytes()))
    demand(set(data) == set(parent))
    for source, sample in data.items():
        demand(sample["sample"] == parent[source]["sample"])
        demand(set(sample["bytes"]) == set(parent[source]["bytes"]))
        for order, stats in sample["bytes"].items():
            demand(set(stats) == {"rows", "shared", "runs"})
            for pair in stats.values():
                demand(len(pair) == 2 and all(type(v) is int and v > 0 for v in pair))
            n = parent[source]["groups"]["base"]["description"]["groups"]
            demand(
                stats["rows"][0] + 2 * n == parent[source]["bytes"][order]["rows"][0]
            )
    return data


def summarize(source, path):
    rows, info = read(source, path)
    result = {
        "input_sha256": FILES[source][1],
        "currency": CURRENCIES[source],
        "sample": info,
        "groups": {},
        "bytes": sizes(groups(rows, "base")),
    }
    for scope in SCOPES:
        cells = groups(rows, scope)
        result["groups"][scope] = {
            "description": score(cells),
            "other_items": predict(cells),
            "three_agree": predict(cells, True),
        }
    return result


def verify(data):
    demand(set(data) == set(FILES))
    for source, report in data.items():
        demand(
            report["input_sha256"] == FILES[source][1]
            and report["currency"] == CURRENCIES[source]
        )
        info = report["sample"]
        demand(info["rows"] == sum(info["rejected"].values()) + info["accepted_rows"])
        demand(
            info["items"] + info["also_unknown"] + info["conflicting_only"]
            == info["unique_with_price"]
            <= info["accepted_rows"]
        )
        demand(
            0 <= info["free_items"] <= info["items"]
            and 1 <= info["sellers"] <= info["items"]
        )
        demand(set(report["groups"]) == set(SCOPES))
        for row in report["groups"].values():
            desc = row["description"]
            demand(desc["singleton"] + desc["multi_items"] == info["items"])
            demand(desc["singleton"] + desc["multi"] == desc["groups"])
            demand(0 <= desc["uniform"] + desc["mixed_threshold"] <= desc["multi"])
            demand(2 * desc["uniform"] <= desc["uniform_items"] <= desc["multi_items"])
            demand(
                0
                <= desc["min_threshold_errors"]
                <= desc["min_errors"]
                <= desc["multi_items"] - desc["uniform_items"]
            )
            demand(
                desc["min_threshold_errors"]
                >= desc["multi"] - desc["uniform"] - desc["mixed_threshold"]
            )
            demand(row["other_items"]["abstain"] == desc["singleton"])
            for name in ("other_items", "three_agree"):
                tally = row[name]
                demand(all(type(v) is int and v >= 0 for v in tally.values()))
                demand(sum(tally.values()) == info["items"])
            demand(row["three_agree"]["abstain"] >= row["other_items"]["abstain"])
        demand(set(report["bytes"]) == {"original", "id", "price"})
        for table in report["bytes"].values():
            demand(set(table) == set(FORMATS))
            for pair in table.values():
                demand(len(pair) == 2 and all(type(v) is int and v > 0 for v in pair))
    return data


SIZES = (2, 10, 100, 1000)


def follow(source, path):
    rows, info = read(source, path, rounded=True)
    cells = groups(rows, "base")
    result = {"sample": info, "base": score(cells), "by_size": {}}
    for n in SIZES:
        panel = [g for g in cells if len(g) >= n]
        uniform = [g for g in panel if len({x.fee for x in g}) == 1]
        # Same catalog coordinates, isolates the distribution of uniform sellers.
        cost = sizes(uniform)["id"] if uniform else None
        result["by_size"][str(n)] = {
            "groups": len(panel),
            "items": sum(map(len, panel)),
            "uniform": len(uniform),
            "uniform_items": sum(map(len, uniform)),
            "free": sum(g[0].fee == 0 for g in uniform),
            "free_items": sum(len(g) for g in uniform if g[0].fee == 0),
            "rows_bytes": cost["rows"] if cost else None,
            "uniform_bytes": cost["uniform"] if cost else None,
        }
    return result


def verify_follow(data):
    demand(set(data) == set(FILES))
    for sample in data.values():
        base = sample["base"]
        info = sample["sample"]
        demand(info["items"] == base["singleton"] + base["multi_items"])
        demand(set(sample["by_size"]) == {str(n) for n in SIZES})
        previous = None
        for n in SIZES:
            part = sample["by_size"][str(n)]
            if previous is None:
                demand(
                    part["groups"] == base["multi"]
                    and part["items"] == base["multi_items"]
                )
                demand(
                    part["uniform"] == base["uniform"]
                    and part["uniform_items"] == base["uniform_items"]
                )
            for key in (
                "groups",
                "items",
                "uniform",
                "uniform_items",
                "free",
                "free_items",
            ):
                demand(
                    type(part[key]) is int
                    and part[key] >= 0
                    and (previous is None or part[key] <= previous[key])
                )
            demand(part["free"] <= part["uniform"] <= part["groups"])
            demand(part["free_items"] <= part["uniform_items"] <= part["items"])
            for field, count in (
                ("items", "groups"),
                ("uniform_items", "uniform"),
                ("free_items", "free"),
            ):
                demand(
                    part[field] >= n * part[count]
                    and bool(part[field]) == bool(part[count])
                )
            for kind in ("rows_bytes", "uniform_bytes"):
                amount = part[kind]
                if part["uniform"]:
                    demand(
                        len(amount) == 2
                        and all(type(v) is int and v > 0 for v in amount)
                    )
                else:
                    demand(amount is None)
            previous = part
    return data


def complete(source, path):
    rows, unassigned = read(source, path, complete=True)
    cells = groups(rows, "base")
    return {
        "unassigned_rows": unassigned,
        "base": score(cells),
        "large": score([g for g in cells if len(g) >= 100]),
    }


def verify_complete(data):
    parent = verify(json.loads(REPORT.read_bytes()))
    demand(set(data) == set(parent))
    for source, sample in data.items():
        demand(
            0
            <= sample["unassigned_rows"]
            <= sum(parent[source]["sample"]["rejected"].values())
        )
        previous = parent[source]["groups"]["base"]["description"]
        for key, n in (("base", 2), ("large", 100)):
            stats = sample[key]
            demand(set(stats) == set(previous))
            demand(
                all(type(v) is int and 0 <= v <= previous[k] for k, v in stats.items())
            )
            demand(stats["groups"] == stats["singleton"] + stats["multi"])
            demand(stats["uniform"] <= stats["multi"])
            demand(n * stats["multi"] <= stats["multi_items"])
            demand(
                n * stats["uniform"] <= stats["uniform_items"] <= stats["multi_items"]
            )
            previous = stats
        demand(sample["large"]["singleton"] == 0)
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--inputs", nargs=2, type=Path, metavar=("WISH_ZIP", "EBAY_ZIP"))
    cli.add_argument("--save", action="store_true")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument(
        "--complete",
        action="store_true",
        help="discard groups with identified exclusions",
    )
    mode.add_argument(
        "--flat", action="store_true", help="compare delimiter-free arrays of fees"
    )
    mode.add_argument(
        "--follow",
        action="store_true",
        help="also restore near-cent prices and report scale sensitivity",
    )
    args = cli.parse_args()
    target, analyse, validate = REPORT, summarize, verify
    if args.follow:
        target, analyse, validate = FOLLOW, follow, verify_follow
    if args.flat:
        target, analyse, validate = FLAT, flat, verify_flat
    if args.complete:
        target, analyse, validate = COMPLETE, complete, verify_complete
    if args.inputs:
        data = validate(
            {s: analyse(s, p) for s, p in zip(FILES, args.inputs, strict=True)}
        )
        if args.save:
            with target.open("x") as output:
                output.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        else:
            demand(data == json.loads(target.read_bytes()))
    elif args.save:
        cli.error("Supply both input archives for a new aggregate")
    else:
        data = validate(json.loads(target.read_bytes()))
    for k, v in data.items():
        print(k, v["groups"]["base"] if target == REPORT else v)


if __name__ == "__main__":
    main()
