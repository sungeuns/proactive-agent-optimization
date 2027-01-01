"""First valid campaign alerts while disconnected. Noncommercial aggregate research."""

import json
import sys
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-dropstart-prior-plan.ko.md"
OUT = ROOT / "results/catch-renew-dropstart-prior.json"
PIN = "2043e9f82663740685cdaa5f4d6b218f7571659421a90029cc02130db2253012"
BLOCKS = ("city_oct", "city_new", "city_dec", "bareket", "good_dec", "netiv_dec")
LAGS = (2, 3, 7)
FLAGS = ("exact", "price", "end", "terms", "noDay", "noShop", "absent", "unclear")
FIELDS = (
    "n",
    "overlap",
    "back",
    "backNewPrice",
    "backMissingShop",
    "missExpired",
    "missOther",
    "onTime",
    "onTimeBack",
    "onTimeExpired",
    "onTimeAlone",
    "freshItem",
    "freshOnTime",
    "pre",
    "exactBack",
    "exactExpired",
    "exactAlone",
    "exactFresh",
    "priceMatchBack",
    "dayAhead",
    "dayAheadExact",
    "editedEnd",
    *FLAGS,
)


def need(ok):
    if not ok:
        raise ValueError("inconsistent offline start study")


class Offer(NamedTuple):
    end: int
    price: int
    terms: bytes


class Frame(NamedTuple):
    shops: set
    active: dict
    previews: dict
    busy: set
    multiple: set


def read(row, day, previous):
    units = previous.Items()
    path, info = row
    actual, offers, audit = previous.source.archive.read(path, units)
    need(
        actual.toordinal() == day
        and audit["sha256"] == info["sha256"]
        and audit["bytes"] == info["bytes"]
    )
    active = {}
    precast = {}
    busy = set()
    overlap = set()
    for ident, promo in offers.items():
        begin = promo.start.toordinal()
        end = promo.end.toordinal()
        if day >= end or begin >= day + max(LAGS):
            continue
        store = ident[:2]
        for sku, price in units[ident][0].items():
            product = (store, sku)
            key = (store, sku, ident[2], begin)
            if begin > day:
                if price:
                    precast[key] = Offer(end, price, promo.terms)
            else:
                if product in busy:
                    overlap.add(product)
                busy.add(product)
                if begin > day - max(LAGS):
                    active[key] = Offer(end, price, promo.terms)
    return Frame({k[:2] for k in offers}, active, precast, busy, overlap)


def compare(day, key, copy):
    if day is None:
        return "noDay"
    if key[0] not in day.shops:
        return "noShop"
    row = day.active.get(key)
    if row is None:
        return "absent"
    if not row.price:
        return "unclear"
    if row.price != copy.price:
        return "price"
    if row.end != copy.end:
        return "end"
    if row.terms != copy.terms:
        return "terms"
    return "exact"


def scheduled(frame, origin, back):
    return {
        key: notice for key, notice in frame.previews.items() if origin < key[3] < back
    }


def trial(frames, origin, back):
    before, after = frames[origin], frames[back]
    predicted = scheduled(before, origin, back)
    x = Counter(dict.fromkeys(FIELDS, 0))
    days = range(origin + 1, back)
    first = {}
    for day in days:
        if day not in frames:
            continue
        for key, row in frames[day].active.items():
            if (
                key[0] in before.shops
                and origin < key[3] <= day < row.end
                and row.price
            ):
                first.setdefault(key, (day, row))
    for key, (day, row) in first.items():
        later = after.active.get(key)
        caught = bool(later and later.price and back < later.end)
        shop = key[0] in after.shops
        expired = not caught and shop and row.end <= back
        launch = key[3] == day
        fresh = key[:2] not in before.busy
        alone = key[:2] not in frames[day].multiple
        x["n"] += 1
        x["overlap"] += int(not alone)
        x["freshItem"] += int(fresh)
        x["back"] += int(caught)
        x["backNewPrice"] += int(caught and later.price != row.price)
        x["backMissingShop"] += int(not shop)
        x["missExpired"] += int(expired)
        x["missOther"] += int(not caught and shop and not expired)
        x["onTime"] += int(launch)
        x["onTimeBack"] += int(launch and caught)
        x["onTimeExpired"] += int(launch and expired)
        x["onTimeAlone"] += int(launch and alone)
        x["freshOnTime"] += int(launch and fresh)
    for key, copy in predicted.items():
        day = key[3]
        reason = compare(frames.get(day), key, copy)
        x["pre"] += 1
        x[reason] += 1
        x["dayAhead"] += int(day == origin + 1)
        if reason in ("exact", "price", "terms", "end"):
            need(first[key][0] == day)
            x["editedEnd"] += int(first[key][1].end != copy.end)
        if reason in ("exact", "terms", "end"):
            later = after.active.get(key)
            caught = bool(later and later.price and back < later.end)
            x["priceMatchBack"] += int(caught)
            if reason == "exact":
                x["exactBack"] += int(caught)
                x["exactExpired"] += int(
                    not caught and key[0] in after.shops and copy.end <= back
                )
                x["exactAlone"] += int(key[:2] not in frames[day].multiple)
                x["exactFresh"] += int(key[:2] not in before.busy)
                x["dayAheadExact"] += int(day == origin + 1)
    return {
        "days": back - origin,
        "gaps": sum(d not in frames for d in days),
        "counts": dict(x),
    }


def extract(files, previous):
    frames = {}
    trials = []
    for record in sorted(files, key=lambda x: x[1]["day"]):
        day = date.fromisoformat(record[1]["day"]).toordinal()
        need(day not in frames)
        frames = {d: f for d, f in frames.items() if d >= day - max(LAGS)}
        frames[day] = read(record, day, previous)
        for lag in LAGS:
            if day - lag in frames:
                trials.append(trial(frames, day - lag, day))
    return {"files": len(files), "trials": trials}


def capture():
    from . import catch_renew_nowfeed_prior as previous

    src = previous.source
    book = src.frozen()
    need(src.manifest() == book["files"])
    groups = {}
    for name, files in src.files().items():
        groups[name] = extract(files, previous)
        print(name, len(groups[name]["trials"]), file=sys.stderr, flush=True)
    return {
        "source": src.PIN,
        "parsers": {
            m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (previous, previous.panel, src, src.archive)
        },
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "credit": book["credit"]
        | {
            "changes": "Noncommercial launch and reconnection aggregate comparisons only."
        },
        "groups": groups,
    }


def check(x):
    need(set(x) == set(FIELDS) and all(type(v) is int and v >= 0 for v in x.values()))
    need(
        x["n"]
        == sum(x[k] for k in ("back", "backMissingShop", "missExpired", "missOther"))
    )
    need(x["pre"] == sum(x[k] for k in FLAGS))
    need(x["backNewPrice"] <= x["back"])
    need(x["overlap"] <= x["n"] and x["freshItem"] <= x["n"])
    need(x["exactBack"] <= x["priceMatchBack"] <= x["onTimeBack"] <= x["back"])
    need(x["onTime"] <= x["n"] and x["onTimeBack"] <= x["onTime"])
    need(x["exact"] + x["end"] + x["price"] + x["terms"] <= x["onTime"])
    need(x["editedEnd"] >= x["end"] and x["editedEnd"] <= x["end"] + x["price"])
    need(x["exactBack"] + x["exactExpired"] <= x["exact"])
    need(x["exactExpired"] <= x["onTimeExpired"] <= x["missExpired"])
    need(x["onTimeExpired"] + x["onTimeBack"] <= x["onTime"])
    need(
        x["exact"] - x["exactBack"]
        <= x["onTime"] - x["onTimeBack"]
        <= x["n"] - x["back"]
    )
    need(x["exactAlone"] <= x["onTimeAlone"] <= min(x["onTime"], x["n"] - x["overlap"]))
    need(x["exactFresh"] <= x["freshOnTime"] <= min(x["onTime"], x["freshItem"]))
    need(max(x["exactAlone"], x["exactFresh"]) <= x["exact"])
    need(
        x["dayAheadExact"] <= min(x["exact"], x["dayAhead"])
        and x["dayAhead"] <= x["pre"]
    )


def combine(rows):
    total = Counter(dict.fromkeys(FIELDS, 0))
    for r in rows:
        total.update(r["counts"])
    check(total)
    return dict(total)


def claims(x, *, price_only):
    """Ex post evidence bounds. The offline device cannot inspect the future."""
    unknown = sum(x[k] for k in ("noDay", "noShop", "absent", "unclear"))
    matches = x["exact"] + (x["end"] + x["terms"] if price_only else 0)
    advanced = x["priceMatchBack"] if price_only else x["exactBack"]
    need(0 <= advanced <= matches <= x["pre"] - unknown)
    return {
        "first": matches,
        "earlier": advanced,
        "additional": matches - advanced,
        "unconfirmed": unknown,
        "mismatchMin": x["pre"] - matches - unknown,
        "mismatchMax": x["pre"] - matches,
    }


def sensitivity(x, coverage, error):
    """All outputs are in ten-thousandths of an expected alert."""
    need(all(type(v) is int and 0 <= v <= 100 for v in (coverage, error)))
    available = x["onTime"]
    early = x["onTimeBack"]
    gain = available - early
    success = coverage * (100 - error)
    potential = available * success
    return {
        "first": potential,
        "wrong": available * coverage * error,
        "advanced": early * success,
        "additional": gain * success,
        "additionalLow": max(0, potential - early * 10000),
        "additionalHigh": min(potential, gain * 10000),
        "scheduledExpired": x["onTimeExpired"] * success,
        "ever": x["back"] * 10000 + gain * success,
    }


def verify(doc):
    need(doc["groups"].keys() == set(BLOCKS))
    need(sum(s["files"] for s in doc["groups"].values()) == 69)
    for g in doc["groups"].values():
        need(g["files"] >= 2 and 0 < len(g["trials"]) <= len(LAGS) * (g["files"] - 1))
        for tr in g["trials"]:
            need(tr["days"] in LAGS and 0 <= tr["gaps"] < tr["days"])
            x = tr["counts"]
            check(x)
            if tr["gaps"] == 0:
                need(x["noDay"] == 0)
            if tr["days"] == 2:
                need(x["pre"] == x["dayAhead"] and x["n"] == x["onTime"])
            if tr["days"] == tr["gaps"] + 1:
                need(x["n"] == 0 and x["pre"] == x["noDay"])


def summary(doc):
    result = {}
    for name, group in doc["groups"].items():
        for days in LAGS:
            for gap in (False, True):
                rows = [
                    t
                    for t in group["trials"]
                    if t["days"] == days and bool(t["gaps"]) == gap
                ]
                if not rows:
                    continue
                x = combine(rows)
                at_return = [r for r in rows if not r["counts"]["backMissingShop"]]
                result[f"{name}/{days}/{'gaps' if gap else 'complete'}"] = {
                    "windows": len(rows),
                    "withPreview": sum(bool(t["counts"]["pre"]) for t in rows),
                    "counts": x,
                    "contract": claims(x, price_only=False),
                    "unitOnly": claims(x, price_only=True),
                    "allBranchesAtReturn": {
                        "windows": len(at_return),
                        "counts": combine(at_return),
                    },
                    "sensitivity10000": {
                        f"{pct}/{err}": sensitivity(x, pct, err)
                        for pct in (10, 50, 100)
                        for err in (0, 1, 5, 20)
                    },
                }
    return result


def main(args):
    need(args in ([], ["--raw"]))
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    verify(doc)
    if args:
        need(doc == capture())
    print(json.dumps(summary(doc), sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
