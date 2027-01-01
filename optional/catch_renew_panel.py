"""Disjoint PromoFull blocks. No store, SKU, amount or promotion IDs leave extraction."""

import hashlib
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from . import catch_batch_history as batches
from . import catch_seen_history as earlier

ROOT, need, encode = earlier.ROOT, earlier.need, earlier.encode
panel = batches.panel
FILE = earlier.FILE.with_name("catch-renew-panel.json")
PLAN = earlier.PLAN.with_name("catch-renew-panel-plan.ko.md")
PLAN_HASH = "098d0e2720206bd8a268478a1fdef20643b6c6bc5221249f99224df30c0eaff0"
EVIDENCE_HASH = "f423a0ae325daa50534527d063cbc7821504b1002a07509fe54fcdca7c7c68dc"
CITY = ("city_oct", "city_new", "city_dec")
NETIV = ("netiv_nov", "netiv_dec")
SENSITIVITY = "netiv_dec2"
CREDIT = earlier.CREDIT | {
    "changes": "Anonymous within-item equality labels, price ranks and date offsets for a noncommercial replay of campaign alerts."
}


def sources():
    """Check the full 61-file manifest before choosing last versions per day."""
    need(batches.digest(PLAN) == PLAN_HASH and batches.digest(panel.OUT) == panel.PIN)
    metadata = json.loads(panel.OUT.read_bytes())["source"]
    old = {row["sha256"] for block in earlier.sources().values() for _, row in block}
    all_hashes = {
        row["sha256"] for source in metadata.values() for row in source["files"]
    }
    need(len(all_hashes) == 61 and not all_hashes & old)
    result = {}
    for label in CITY + NETIV:
        name = batches.BLOCKS[label][0]
        by_day = {}
        for row in metadata[name]["files"]:
            day = row["day"]
            if day not in by_day or row["version"] > by_day[day]["version"]:
                by_day[day] = row
        result[label] = [
            (panel.path_for(ROOT / "artifacts", name, by_day[d]["version"]), by_day[d])
            for d in batches.calendar(label)
        ]
    need(sum(map(len, result.values())) == 55)
    return result


def anonymize(path):
    prices = {
        p: i for i, p in enumerate(sorted({r[0] for r in path if isinstance(r, tuple)}))
    }
    ids, terms = {}, {}
    result = []
    for row in path:
        if isinstance(row, tuple):
            amount, number, start, end, detail = row
            result.append(
                (
                    prices[amount],
                    ids.setdefault(number, len(ids)),
                    start,
                    end,
                    terms.setdefault(detail, len(terms)),
                )
            )
        else:
            result.append(row)
    return tuple(result)


def extract_block(job):
    label, files = job
    blocks = {}
    for i, (path, meta) in enumerate(files):
        actual, snapshot = panel.parse(path)
        need(
            meta == actual | {"version": meta["version"]}
            and meta["day"] == str(snapshot.day)
        )
        if i == 0 or (label == "netiv_nov" and i == 3):
            if i:
                need(str(snapshot.day) == "2026-12-02")
            cohort = {
                k: [] for k, rates in snapshot.rates.items() if batches.unique(rates)
            }
            blocks[label if not i else SENSITIVITY] = (snapshot.day, cohort)
        for origin, cohort in blocks.values():
            for key, pathway in cohort.items():
                if key[0] not in snapshot.stores:
                    entry = "branch"
                elif key not in snapshot.rates:
                    entry = "absent"
                elif (offer := batches.unique(snapshot.rates[key])) is None:
                    entry = "many"
                else:
                    amount, ident, record = offer
                    entry = (
                        amount,
                        ident,
                        (record.start - origin).days,
                        (record.end - origin).days,
                        record.terms,
                    )
                pathway.append(entry)
        print(label, snapshot.day, flush=True)
    out = {}
    for name, (origin, cohort) in blocks.items():
        branches = Counter(k[0] for k in cohort)
        states = Counter(anonymize(p) for p in cohort.values())
        out[name] = {
            "date": str(origin),
            "branch_sizes": sorted(Counter(branches.values()).items()),
            "paths": sorted([[path, n] for path, n in states.items()], key=encode),
        }
    return out


def extract():
    jobs = sources()
    output = {}
    for job in jobs.items():
        output.update(extract_block(job))
    return json.loads(encode(output))


# State is per branch and SKU. The unit amount is included with every public key.
FIELDS = {
    "price": (0,),
    "id": (0, 1),
    "dates": (0, 2, 3),
    "both": (0, 1, 2, 3),
    "start": (0, 2),
    "id_start": (0, 1, 2),
}
METHODS = (*FIELDS, "state", "patrol", "full", "record_low")
KINDS = ("new", "cut", "shorter", "longer", "repeat", "other")
EXTRA = (
    "same_price_new",
    "new_number",
    "reused_number",
    "overlap",
    "adjacent",
    "separated",
    "same_price_start",
    "cut_incumbent",
    "correction_only",
    "return_after_gap",
)
HOLD = ("branch", "absent", "many", "high")
AUDIT = ("enrolled", "branches", "reads", "slots", "active", *HOLD, *KINDS, *EXTRA)


def active(row, cap):
    if type(row) is str:
        return row
    return "high" if row[0] > cap else None


def classify(path):
    """Annotate for grading. Never pass these labels to a query policy."""
    minimum, previous = {}, {}
    numbers, variants, start_prices = {}, set(), set()
    base = path[0][0]
    for t, row in enumerate(path):
        cause = active(row, base)
        if cause:
            yield (cause,)
            continue
        cost, ident, start, end, detail = row
        episode = (ident, start)
        extra = []
        if t == 0:
            kind = "registration"
        elif episode not in previous and start > 0:
            kind = "new"
            extra.append("reused_number" if ident in numbers else "new_number")
            if ident in numbers:
                until = numbers[ident]
                extra.append(
                    "overlap"
                    if start < until
                    else "adjacent"
                    if start == until
                    else "separated"
                )
            if cost == base:
                extra.append("same_price_new")
            if (start, cost) in start_prices:
                extra.append("same_price_start")
        elif episode in minimum and cost < minimum[episode]:
            kind = "cut"
            if start <= 0:
                extra.append("cut_incumbent")
        elif (
            episode in previous
            and cost == previous[episode][0]
            and end != previous[episode][3]
        ):
            kind = "shorter" if end < previous[episode][3] else "longer"
            if detail == previous[episode][4]:
                extra.append("correction_only")
        elif (cost, ident, start, end) in variants:
            kind = "repeat"
        else:
            kind = "other"
        if t and active(path[t - 1], base):
            extra.append("return_after_gap")
        previous[episode] = row
        minimum[episode] = min(cost, minimum.get(episode, cost))
        variants.add((cost, ident, start, end))
        numbers[ident] = end
        start_prices.add((start, cost))
        yield (kind, *extra)


def checks(path, days, method):
    """Advance in publication order, using the prior receipt for hidden expiration."""
    need(method in METHODS and len(path) == len(days))
    base = path[0][0]
    previous = base
    expiry = path[0][3]
    inspected = set()
    floors = {}
    for t, (row, day) in enumerate(zip(path, days, strict=True)):
        if active(row, base):
            previous = None
            continue
        cost = row[0]
        if method in FIELDS:
            token = tuple(row[i] for i in FIELDS[method])
            query = token not in inspected
            inspected.add(token)
        elif method in ("state", "patrol"):
            query = (
                previous != cost or day >= expiry or (method == "patrol" and t % 3 == 0)
            )
            if query:
                expiry = row[3]
        elif method == "record_low":
            # All these fields are public under this idealized intervention.
            identity = (row[1], row[2])
            query = cost < floors[identity] if identity in floors else row[2] > 0
            floors[identity] = min(cost, floors.get(identity, cost))
        else:
            query = True
        if t and query:
            yield t
        previous = cost


def validate_path(path, days):
    need(len(path) == len(days) and type(path[0]) is list)
    ids, details, prices = set(), set(), set()
    for row, day in zip(path, days, strict=True):
        if type(row) is str:
            need(row in HOLD[:3])
            continue
        need(type(row) is list and len(row) == 5 and all(type(x) is int for x in row))
        price, ident, start, end, detail = row
        need(
            start <= day < end
            and 0 <= ident <= len(ids)
            and 0 <= detail <= len(details)
        )
        prices.add(price)
        ids.add(ident)
        details.add(detail)
    need(prices == set(range(len(prices))))


def score(block, days):
    need(days[0] == 0 and sorted(set(days)) == days and len(days) >= 2)
    audit = Counter(dict.fromkeys(AUDIT, 0))
    methods = {m: Counter(dict.fromkeys((*KINDS, *EXTRA), 0)) for m in METHODS}
    sizes = block["branch_sizes"]
    need(all(type(x) is int and x > 0 for pair in sizes for x in pair))
    need(sorted({s for s, _ in sizes}) == [s for s, _ in sizes])
    audit["branches"] = sum(n for _, n in sizes)
    audit["reads"] = sum(((s + 99) // 100) * n for s, n in sizes) * (len(days) - 1)
    keys = set()
    for path, n in block["paths"]:
        need(type(n) is int and n > 0)
        validate_path(path, days)
        key = encode(path)
        need(key not in keys)
        keys.add(key)
        audit["enrolled"] += n
        events = list(classify(path))
        for labels in events[1:]:
            for item in labels:
                audit[item] += n
        for m, result in methods.items():
            for tick in checks(path, days, m):
                for item in events[tick]:
                    result[item] += n
    need(sum(s * n for s, n in sizes) == audit["enrolled"])
    audit["slots"] = audit["enrolled"] * (len(days) - 1)
    audit["active"] = sum(audit[k] for k in KINDS)
    need(audit["active"] + sum(audit[k] for k in HOLD) == audit["slots"])
    for r in methods.values():
        r["checks"] = sum(r[k] for k in KINDS)
        r["useful"] = r["new"] + r["cut"]
        r["missed"] = audit["new"] + audit["cut"] - r["useful"]
        r["extra"] = r["checks"] - r["useful"]
        r["operations"] = r["checks"] + audit["reads"]
        need(r["new"] == r["new_number"] + r["reused_number"])
        need(r["reused_number"] == r["overlap"] + r["adjacent"] + r["separated"])
    need(methods["full"]["checks"] == audit["active"])
    need(methods["record_low"]["missed"] == methods["record_low"]["extra"] == 0)
    need(methods["both"]["missed"] == methods["id_start"]["missed"] == 0)
    return {"audit": audit, "methods": methods}


def aggregate(blocks):
    audit = Counter()
    methods = {m: Counter() for m in METHODS}
    for block in blocks:
        audit.update(block["audit"])
        for m in METHODS:
            methods[m].update(block["methods"][m])
    return {"audit": audit, "methods": methods}


def report(evidence):
    files = sources()
    files[SENSITIVITY] = files["netiv_nov"][3:]
    need(set(evidence) == set(files))
    scores = {}
    for name, paths in files.items():
        dates = [date.fromisoformat(r["day"]) for _, r in paths]
        need(str(dates[0]) == evidence[name]["date"])
        scores[name] = score(evidence[name], [(d - dates[0]).days for d in dates])
    for label, names in (("city", CITY), ("netiv", NETIV), ("primary", CITY + NETIV)):
        scores[label] = aggregate(scores[k] for k in names)
    return scores


def build(evidence):
    need(hashlib.sha256(encode(evidence)).hexdigest() == EVIDENCE_HASH)
    inputs = batches.sources() | {
        str(p.relative_to(ROOT)): batches.digest(p)
        for p in (PLAN, Path(earlier.__file__), Path(__file__))
    }
    return {
        "inputs": inputs,
        "license": CREDIT,
        "evidence": evidence,
        "score": report(evidence),
    }


def verify(doc):
    need(encode(build(doc["evidence"])) == encode(doc))
    return doc["score"]["primary"]


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--replay"], ["--write"]))
    if sys.argv[1:] == ["--write"]:
        need(not FILE.exists())
        raw = encode(build(extract())) + b"\n"
        with FILE.open("xb") as out:
            out.write(raw)
    data = json.loads(FILE.read_bytes())
    if sys.argv[1:] == ["--replay"]:
        need(encode(extract()) == encode(data["evidence"]))
    result = verify(data)
    print(encode(result["audit"]).decode())
