"""Rebuild shared merchant rules and item exceptions from pinned local panels."""

import argparse
import csv
import json
import re
import zlib
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path

from . import lantern_catchup_panel as panel
from . import lantern_folio_scale as folio
from . import shift_history as archive

PLAN = archive.PLAN.with_name("lantern-terms-groups-plan.ko.md")
OUT = archive.OUT.with_name("lantern-terms-groups.json")
SHIFT_PIN = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
PIN = "a585b5e66d416a3e485b7e8fe5a7a27b640c967665d7e76402e9e7b4971739e0"
GAPS = (1, 3, 7)
MODES = ("full", "delta", "groups", "split", "blocks")
FOLLOW = archive.PLAN.with_name("lantern-terms-groups-follow-plan.ko.md")
SENSITIVITY = archive.PLAN.with_name("lantern-terms-groups-sensitivity-plan.ko.md")
OVERHEAD = 256
FIELDS = ("member", "quantity", "period", "other")
HEAD = {
    "member": "clubid clubs additionaliscoupon additionalrestrictions",
    "quantity": "minqty maxqty minpurchaseamount minnoofitemoffered minnoofitemofered redemptionlimit",
    "period": "promotionstartdate promotionenddate promotionstartdatetime promotionenddatetime promotionstarthour promotionendhour promotiondays",
    "other": "allowmultiplediscounts isgiftitem remarks rewardtype isweightedpromo discounttype discountedprice discountedpricepermida discountrate",
}
FOOT = (
    "minqty",
    "maxqty",
    "minpurchaseamount",
    "itemtype",
    "rewardtype",
    "discountrate",
    "discountedpricepermida",
    "bisweighted",
    "isgiftitem",
)
IGNORE = {
    "found_folder",
    "chainid",
    "subchainid",
    "storeid",
    "promotionupdatetime",
    "promotionupdatedate",
    "promotionid",
    "promotiondescription",
    "groups",
    "promotionitems",
    "bikoretno",
}


def require(ok):
    if not ok:
        raise ValueError("Inconsistent merchant rule evidence")


def sources(root):
    """Return only the latest archive version when a data day repeats."""
    files = {
        name: [
            (v, panel.path_for(root, name, v), meta)
            for meta in entry["files"]
            for v in [meta["version"]]
        ]
        for name, entry in panel.verify()["source"].items()
    }
    files["goodpharm"] = [
        (d["version"], root / "folio-history" / f"goodpharm-{d['version']}.csv", d)
        for d in folio.verify()["source"]["goodpharm"]["files"]
    ]
    require(folio.digest(archive.OUT) == SHIFT_PIN)
    bareket = archive.verify(json.loads(archive.OUT.read_bytes()))["sellers"][
        "bareket"
    ]["files"]
    files["bareket"] = [
        (v, root / "shift-history" / filename, bareket[filename])
        for v in archive.VERSIONS
        for filename in [f"bareket-{v}.csv"]
    ]
    return {
        name: sorted(
            {d["day"]: (v, p, d) for v, p, d in rows}.values(),
            key=lambda row: row[2]["day"],
        )
        for name, rows in files.items()
    }


def heads(row, group):
    remaining = row.keys() - IGNORE
    parts = []
    for field in FIELDS:
        keys = HEAD[field].split()
        parts.append(tuple(row.get(k, "") for k in keys))
        remaining -= set(keys)
    require(not remaining)
    parts[1] += (group.get("minpurchaseamount", ""),)
    parts[3] += (group.get("groupid", ""), group.get("discounttype", ""))
    return tuple(parts)


@lru_cache(maxsize=1024)
def members(grouped, raw, price_all):
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return "structure"
    if type(data) is not dict or (grouped and set(data) != {"group"}):
        return "structure"
    group = data["group"] if grouped else {}
    if type(group) is not dict or set(group) - {
        "groupid",
        "minpurchaseamount",
        "promotionitems",
        "discounttype",
    }:
        return "structure"
    items = group.get("promotionitems", data)
    if type(items) is not dict or set(items) not in ({"promotionitem"}, {"item"}):
        return "structure"
    lines = next(iter(items.values()))
    found = {}
    for line in lines if type(lines) is list else [lines]:
        if type(line) is not dict or line.keys() - set(FOOT) - {
            "itemcode",
            "discountedprice",
        }:
            return "structure"
        sku = line.get("itemcode", "")
        if not re.fullmatch(r"[0-9]+", sku) or not sku.strip("0") or sku in found:
            return "duplicate_or_invalid"
        price = line.get("discountedprice", price_all if "item" in items else "")
        if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,4})?", price):
            return "price"
        a, _, b = price.partition(".")
        amount = int(a) * 10000 + int(b.ljust(4, "0"))
        if amount <= 0:
            return "price"
        found[sku] = (amount, *(line.get(k, "") for k in FOOT))
    return (group, found) if found else "structure"


def expand(row):
    grouped = "groups" in row
    result = members(
        grouped,
        row["groups" if grouped else "promotionitems"],
        row.get("discountedprice", ""),
    )
    if type(result) is str:
        return result
    group, lines = result
    return heads(row, group), lines


def load(path, meta, chosen):
    require(
        path.stat().st_size == meta["bytes"] and folio.digest(path) == meta["sha256"]
    )
    day = date.fromisoformat(meta["day"])
    snap = archive.a.Snapshot(day)
    rows = {}
    old = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in archive.a.c.restore(csv.DictReader(f)):
                store = row["chainid"], row["storeid"]
                if chosen is not None and store not in chosen:
                    continue
                match = archive.a.h.PATTERN.fullmatch(row.pop("file_name"))
                require(match)
                if store == match.group(1, 2) and date.fromisoformat(match[3]) == day:
                    k = (*store, row["promotionid"])
                    rows.setdefault(k, row.copy())
                    snap.add(row, match)
    finally:
        csv.field_size_limit(old)
    valid = snap.offers.keys() - snap.blocked
    present = {k[:2] for k in valid}
    if chosen is None:
        chosen = set(sorted(present)[:6])
    shops = {k: {} for k in chosen & present}
    stats = Counter(branches=len(shops))
    for key in valid:
        shop = key[:2]
        offer = snap.offers[key]
        if shop not in shops or not offer.start <= day < offer.end:
            continue
        stats["active"] += 1
        entry = expand(rows[key])
        if type(entry) is str:
            stats[entry] += 1
            continue
        shops[shop][key[-1]] = entry
        stats["groups"] += 1
        lines = entry[1]
        stats["items"] += len(lines)
        stats["multiple"] += int(len(lines) > 1)
        stats["mixed_qty"] += int(len({d[1:4] for d in lines.values()}) > 1)
        stats["mixed_terms"] += int(len({d[1:] for d in lines.values()}) > 1)
        if "groups" not in rows[key] and '"item":' in rows[key]["promotionitems"]:
            stats["group_amount"] += len(lines)
    return shops, stats


def packet(old, new, grouped, blocks=False):
    out = []
    for offer in sorted(old.keys() | new.keys()):
        before, prior = old.get(offer, (None, {}))
        after, current = new.get(offer, (None, {}))
        if before == after and prior == current:
            continue
        if grouped and not current:
            out.append([offer, None])
            continue
        changes = []
        for sku in sorted(prior.keys() | current.keys()):
            item = current.get(sku)
            if item == prior.get(sku) and (grouped or before == after):
                continue
            if grouped:
                changes.append([sku, item])
            else:
                out.append([offer, sku, [after, item] if item else None])
        if grouped:
            patch = after if before != after else 0
            if blocks and patch and before:
                patch = [
                    [j, y]
                    for j, (x, y) in enumerate(zip(before, after, strict=True))
                    if x != y
                ]
            out.append([offer, patch, changes])
    return out


def restore(old, msg, grouped, blocks=False):
    result = {k: (h, dict(v)) for k, (h, v) in old.items()}
    for row in msg:
        k = row[0]
        if grouped and row[1] is None:
            del result[k]
            continue
        prev, items = result.get(k, (None, {}))
        if grouped:
            head, changes = row[1:]
            if head == 0:
                head = prev
            elif blocks and prev is not None:
                updated = list(prev)
                seen = set()
                for index, value in head:
                    require(
                        type(index) is int
                        and 0 <= index < len(FIELDS)
                        and index not in seen
                    )
                    seen.add(index)
                    updated[index] = value
                head = updated
        else:
            head, item = row[2] if row[2] else (prev, None)
            changes = [(row[1], item)]
        for code, terms in changes:
            if terms is None:
                del items[code]
            else:
                items[code] = tuple(terms)
        if items:
            require(head)
            result[k] = (tuple(tuple(part) for part in head), items)
        else:
            del result[k]
    return result


def cost(old, new, grouped, blocks=False):
    patch = packet(old, new, grouped, blocks)
    raw = json.dumps(patch, ensure_ascii=False, separators=(",", ":")).encode()
    require(restore(old, json.loads(raw), grouped, blocks) == new)
    return [len(patch), len(raw), len(zlib.compress(raw, 6))]


def changes(old, new):
    counts = Counter(branches=1)
    for key in old.keys() | new.keys():
        a, prev = old.get(key, (None, {}))
        b, curr = new.get(key, (None, {}))
        counts["added"] += len(curr.keys() - prev.keys())
        counts["removed"] += len(prev.keys() - curr.keys())
        counts["prior"] += len(prev)
        counts["current"] += len(curr)
        counts["groups"] += int(bool(curr))
        counts["modified_groups"] += int(a != b or prev != curr)
        if a is None or b is None:
            continue
        changed = [k for k, x, y in zip(FIELDS, a, b, strict=True) if x != y]
        affected = exceptions = 0
        for code in prev.keys() & curr.keys():
            x, y = prev[code], curr[code]
            if x[0] != y[0]:
                counts["different_amount"] += 1
                continue
            counts["same_amount"] += 1
            extra = x != y
            if not (changed or extra):
                counts["adjacent_edit"] += int(prev != curr)
                continue
            affected += 1
            exceptions += int(extra)
            counts["modified"] += 1
            counts["common"] += int(bool(changed))
            counts["item"] += int(extra)
            counts["both"] += int(extra and bool(changed))
            counts["member"] += int("member" in changed)
            counts["club"] += int(a[0][:2] != b[0][:2])
            counts["coupon"] += int(a[0][2] != b[0][2])
            counts["restriction"] += int(a[0][3] != b[0][3])
            counts["item_quantity"] += int(x[1:4] != y[1:4])
            counts["miss_quantity"] += int(not changed and x[1:4] != y[1:4])
            counts["item_rate"] += int(x[6] != y[6])
            counts["miss_rate"] += int(not changed and x[6] != y[6])
            counts["common_rate"] += int(a[3][8] != b[3][8])
            counts["rate_format_only"] += int(
                x == y
                and a[:3] == b[:3]
                and a[3][:8] == b[3][:8]
                and a[3][9:] == b[3][9:]
                and {a[3][8], b[3][8]} == {"", "''"}
            )
            counts["period"] += int("period" in changed)
            counts["deadline"] += int(
                (a[2][1], a[2][3], a[2][5]) != (b[2][1], b[2][3], b[2][5])
            )
            counts["quantity"] += int("quantity" in changed or x[1:4] != y[1:4])
            counts["other"] += int("other" in changed or x[4:] != y[4:])
        counts["review_groups"] += int(affected > 0)
        counts["common_checks"] += int(affected > 0 and bool(changed))
        counts["block_checks"] += len(changed) if affected else 0
        counts["exception_checks"] += exceptions
    return counts


def evaluate(earlier, later):
    stats = Counter()
    costs = {name: [0, 0, 0] for name in MODES}
    for shop in earlier.keys() & later.keys():
        old, new = earlier[shop], later[shop]
        stats.update(changes(old, new))
        for mode in MODES:
            score = cost(
                old if mode in ("delta", "split", "blocks") else {},
                new,
                mode in ("groups", "split", "blocks"),
                mode == "blocks",
            )
            for i, n in enumerate(score):
                costs[mode][i] += n
    return {"counts": stats, "wire": costs}


def normalize(shops):
    def clean(values):
        return tuple("" if x == "''" else x for x in values)

    return {
        shop: {
            k: (
                tuple(clean(block) for block in h),
                {sku: clean(info) for sku, info in rows.items()},
            )
            for k, (h, rows) in offers.items()
        }
        for shop, offers in shops.items()
    }


def build(root):
    out = {}
    for name, files in sources(root).items():
        days = []
        history = []
        normalized = []
        pairs = []
        chosen = None
        for j, (ver, path, meta) in enumerate(files):
            shops, stats = load(path, meta, chosen)
            if chosen is None:
                chosen = set(shops)
            days.append({"day": meta["day"], "version": ver, "stats": stats})
            history.append(shops)
            normalized.append(normalize(shops))
            for gap in GAPS:
                if j < gap:
                    continue
                start = j - gap
                st = history[start]
                both = st.keys() & shops.keys()
                missing = sum(
                    any(s not in obs for obs in history[start + 1 : j]) for s in both
                )
                pairs.append(
                    {
                        "i": start,
                        "j": j,
                        "inside_gap": missing,
                        **evaluate(st, shops),
                        "normalized": evaluate(normalized[start], normalized[j]),
                    }
                )
        out[name] = {"days": days, "pairs": pairs}
        print(name, len(pairs), flush=True)
    return out


def check_pair(row):
    c = Counter(row["counts"])
    wire = row["wire"]
    require(all(type(v) is int and v >= 0 for v in c.values()))
    require(
        c["prior"] - c["removed"]
        == c["current"] - c["added"]
        == c["same_amount"] + c["different_amount"]
    )
    require(c["same_amount"] >= c["modified"] + c["adjacent_edit"])
    require(c["modified"] == c["common"] + c["item"] - c["both"])
    require(c["both"] <= min(c["common"], c["item"]))
    require(c["deadline"] <= c["period"])
    require(
        max(c["club"], c["coupon"], c["restriction"])
        <= c["member"]
        <= c["club"] + c["coupon"] + c["restriction"]
    )
    require(c["miss_quantity"] <= c["item_quantity"] <= min(c["quantity"], c["item"]))
    require(c["miss_rate"] <= c["item_rate"] <= min(c["other"], c["item"]))
    require(max(c["miss_rate"], c["miss_quantity"]) <= c["item"] - c["both"])
    require(c["rate_format_only"] <= c["common_rate"] <= c["other"])
    require(max(c[k] for k in FIELDS) <= c["modified"] <= sum(c[k] for k in FIELDS))
    require(c["exception_checks"] == c["item"])
    require(c["common_checks"] <= c["review_groups"] <= c["modified"])
    require(
        c["common_checks"] <= c["common"]
        and c["common_checks"] <= c["block_checks"] <= 4 * c["common_checks"]
    )
    require(c["common_checks"] + c["item"] >= c["review_groups"])
    require(set(wire) == set(MODES))
    for n, b, z in wire.values():
        require(all(type(v) is int and v >= 0 for v in [n, b, z]))
        require(b >= 2 * c["branches"] and z >= c["branches"])
        if not c["branches"]:
            require(n == b == z == 0)
    require(wire["full"][0] == c["current"])
    require(wire["groups"][0] == c["groups"])
    require(wire["split"][0] == wire["blocks"][0] == c["modified_groups"])
    require(
        wire["delta"][0]
        == sum(c[k] for k in ("added", "removed", "modified", "different_amount"))
    )


def totals(rows):
    c = Counter()
    costs = {}
    for row in rows:
        c.update(row["counts"])
        c.update({key: row[key] for key in ("inside_gap", "absent")})
        c["pairs"] += 1
        if row["elapsed"] != row["gap"]:
            c["longer"] += row["counts"].get("branches", 0)
    c["shared_reviews"] = c["common_checks"] + c["item"]
    c["block_reviews"] = c["block_checks"] + c["item"]
    c["common_only_missed"] = c["item"] - c["both"]
    c["with_related_items"] = c["modified"] + c["adjacent_edit"]
    for tag in MODES:
        n, b, z = [sum(r["wire"][tag][i] for r in rows) for i in range(3)]
        total = z + c["branches"] * OVERHEAD
        costs[tag] = {
            "records": n,
            "plain_bytes": b,
            "compressed_bytes": z,
            "origin_once": total,
            "to_devices": {str(k): total * k for k in (1, 100, 1000)},
        }
    return {"counts": c, "cost": costs}


def compare(rows):
    observed = totals(rows)
    observed["normalized"] = totals([{**row, **row["normalized"]} for row in rows])
    return observed


def summary(raw):
    metadata = sources(archive.ROOT / "artifacts")
    require(set(raw) == set(metadata))
    panels = {}
    combined = defaultdict(list)
    for name, values in raw.items():
        files = metadata[name]
        days = values["days"]
        pairs = values["pairs"]
        require(len(days) == len(files))
        sample = days[0]["stats"]["branches"]
        require(1 <= sample <= 6)
        stats = Counter()
        for row, (version, _, meta) in zip(days, files, strict=True):
            require(row["day"] == meta["day"] and row["version"] == version)
            c = Counter(row["stats"])
            require(all(type(x) is int and x >= 0 for x in c.values()))
            require(c["branches"] <= sample)
            require(
                c["active"]
                == c["groups"] + c["structure"] + c["duplicate_or_invalid"] + c["price"]
            )
            require(c["mixed_qty"] <= c["mixed_terms"] <= c["multiple"] <= c["groups"])
            require(
                c["groups"] + c["multiple"] <= c["items"]
                and c["group_amount"] <= c["items"]
            )
            stats.update(c)
        require(
            [(r["i"], r["j"]) for r in pairs]
            == [(j - g, j) for j in range(len(days)) for g in GAPS if j >= g]
        )
        by_gap = defaultdict(list)
        for row in pairs:
            check_pair(row)
            check_pair(row["normalized"])
            raw_c = Counter(row["counts"])
            clean_c = Counter(row["normalized"]["counts"])
            for key in (
                "prior",
                "current",
                "same_amount",
                "different_amount",
                "added",
                "removed",
                "branches",
                "groups",
            ):
                require(raw_c[key] == clean_c[key])
            require(
                clean_c["modified"] <= raw_c["modified"] - raw_c["rate_format_only"]
            )
            i, j = row["i"], row["j"]
            gap = j - i
            first, last = days[i], days[j]
            span = (
                date.fromisoformat(last["day"]) - date.fromisoformat(first["day"])
            ).days
            require(span >= gap)
            branches = row["counts"].get("branches", 0)
            lo, hi = first["stats"]["branches"], last["stats"]["branches"]
            require(max(0, lo + hi - sample) <= branches <= min(lo, hi))
            require(0 <= row["inside_gap"] <= branches)
            entry = {**row, "absent": sample - branches, "elapsed": span, "gap": gap}
            by_gap[gap].append(entry)
            combined[gap].append(entry)
        panels[name] = {
            "stats": stats,
            "intervals": {str(g): compare(rows) for g, rows in by_gap.items()},
        }
    return {
        "panels": panels,
        "all": {str(g): compare(rows) for g, rows in combined.items()},
    }


def package(raw):
    return {
        "source_pins": [panel.PIN, folio.PIN, SHIFT_PIN],
        "plan_sha256": folio.digest(PLAN),
        "follow_sha256": folio.digest(FOLLOW),
        "sensitivity_sha256": folio.digest(SENSITIVITY),
        "license": "CC BY-NC-SA 3.0 IGO",
        "series": raw,
        "results": summary(raw),
    }


def verify():
    require(folio.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    require(folio.canonical(package(data["series"])) == OUT.read_bytes())
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", type=Path, nargs="?", const=archive.ROOT / "artifacts"
    )
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(folio.canonical(package(build(args.replay))) == folio.canonical(doc))
    for g, res in doc["results"]["all"].items():
        for label, comparison in (
            ("literal", res),
            ("empty_equivalent", res["normalized"]),
        ):
            c = comparison["counts"]
            print(
                f"gap={g} {label} branch_windows={c['branches']} "
                f"equal_amount_edits={c['modified']} shared_reviews={c['shared_reviews']} "
                f"common_only_missed={c['common_only_missed']}"
            )
            print(
                "  modeled_bytes",
                {k: comparison["cost"][k]["origin_once"] for k in MODES},
            )
