"""Verify actual carts, rendered Korean fees, tracker observations and Dunst pixels."""

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

from tools import lantern_tag_local as reader

from . import lantern_bell_repeat as repeat
from . import lantern_bell_run as run
from .lantern_bell_run import ALL, MODES, agent, base, need, pid
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_tag_trial import check_pages
from .lantern_terms_trial import timed

FILE = base.ROOT / "results/measured/lantern-bell.json"
PIN = "58a967bccd7dbe7b8343c7d091585dc6b9c3e142aa09d3d0a16a69ffa7929b74"


SECOND = FILE.with_name("lantern-bell-repeat.json")
PIN2 = "858d7b57e53b529129f494dad4f0b3c0d5ce695ab7821880daed1a8feccc25ea"


def load(path=None, again=False):
    raw = (path or (SECOND if again else FILE)).read_bytes()
    if path is None:
        exact(base.digest(raw), PIN2 if again else PIN)
    doc = json.loads(raw)
    need(canonical(doc) == raw)
    return doc


def amounts(n):
    rows = {s: [111000, 0] for s in ALL}
    rows["LOC01"] = [100000, 0 if n == 1 else 3000]
    if n > 1:
        rows[ALL[n - 1]] = [97001 if n == 3 else 97000, 3000]
    return rows


def target(n):
    return ALL[n - 1] if n == 1 or n > 4 else None


def evaluate_cart(rec, sku, units, lo, hi):
    r = timed(rec, lo, hi)
    normalized = reader.receipt(r["after"])
    exact(r["after"]["id"], pid(sku))
    exact(
        [normalized[k] for k in ("sku", "unit", "shipping", "total")],
        [sku, *units, sum(units)],
    )
    rates = r["after"]["packages"][0]["rates"]
    exact(rates[0]["method_id"], "free_shipping" if units[1] == 0 else "flat_rate")
    exact([entry[0] for entry in r["sizes"]], ["", "/update-customer", "/add-item"])
    need(
        all(
            type(a) is int and type(b) is int and 20 < b < a < 100000
            for _, a, b in r["sizes"]
        )
    )
    need(r["sizes"][2][1] >= len(canonical(r["after"])))
    return sum(b for _, a, b in r["sizes"])


def verify_lists(record, n, old, lo, hi):
    info = timed(record, lo, hi)
    start = record[0]
    for k in ("list", "sale", "cap"):
        block = info[k]
        need(
            start <= block["start"] <= block["finish"] <= record[2]
            and block["queries"] >= 0
        )
        start = block["finish"]
    sale = [ALL[n - 1]] if n >= 2 else []
    for k, skus in (("sale", sale), ("cap", ["BED", "LOC01", *sale])):
        actual = info[k]
        exact([actual["code"], actual["pages"]], [200, int(bool(skus))])
        exact(
            sorted(json.loads(actual["raw"]), key=lambda x: x["sku"]),
            [{"sku": s} for s in sorted(skus)],
        )
    feed = info["list"]
    exact(feed["policy"], "private, no-cache, must-revalidate")
    body = json.dumps({"v": 1, "items": amounts(n)}, separators=(",", ":")).encode()
    exact(feed["tag"], agent.etag(body))
    if n == old:
        exact([feed["raw"], feed["code"]], ["", 304])
    else:
        exact(feed["code"], 200)
        exact(agent.parse(feed["raw"].encode(), feed["tag"]), amounts(n))
    return info


def selected(k, t, old, n):
    if t < 0:
        return [] if k == "local" else list(ALL)
    if k in ("cap", "sale"):
        return (["LOC01"] if k == "cap" else []) + (
            [ALL[n - 1]] if n >= 2 and n != 4 else []
        )
    if k == "edges":
        return sorted(({target(old)} ^ {target(n)}) - {None})
    return [target(n)] if target(n) and (k != "local" or n != old) else []


def stage(row, t, n, old, lo, hi):
    r = timed(row["move"], lo, hi)
    changes = [
        [i, 111000 if i != n else 97001 if i == 3 else 97000]
        for i in dict.fromkeys([old, n])
        if i > 1
    ]
    exact(
        r,
        {
            "prev": old,
            "target": n,
            "updates": changes,
            "rule": {
                "fee": 3000,
                "minimum": 100000 if n == 1 else 105000,
                "before_coupon": False,
            },
        },
    )
    lo = row["move"][2]
    if t >= 0:
        s = ALL[max(1, n) - 1]
        evaluate_cart(row["truth"], s, amounts(n)[s], lo, hi)
        lo = row["truth"][2]
    return verify_lists(row["snapshot"], n, old if t >= 0 else None, lo, hi)


def check_db(db, k, s, lo, hi, t, item, page, hist, tally):
    key = k + "-" + s
    hist[key] += 1
    exact([db["key"], db["history"]], [key, hist[key]])
    cached = k == "stored" and t >= 0
    if cached:
        exact(db["requests"], [])
    else:
        (req,) = db["requests"]
        exact(req[1], page["digest"])
        need(db["start"] <= req[0] <= db["finish"])
    need(lo <= db["start"] <= db["finish"] < hi)
    need(db["start"] // 1000 <= db["last"] <= db["finish"] // 1000)
    unit, fee = amounts(0)[s] if cached else item
    value = unit + fee
    exact(
        [db[x] for x in ("unit", "raw", "page_fee", "fee", "price", "current")],
        [unit, str(fee), fee, fee, value, value],
    )
    hit = db["notified"]
    need(type(hit) is bool and (not hit or value <= 100000))
    tally[key] += int(hit)
    exact(db["total"], tally[key])
    exact(db["title"], f"Price drop: {s} (₩{value:,})" if hit else None)
    return hit, cached


def outcome(item, sku, lo, hi):
    sent, samples = item["screen"]
    need(all(key in (sku, "blank", "unknown") for _, key, _ in samples))
    ref = [[a, "exact" if key == sku else key, b] for a, key, b in samples]
    result = frames([sent, ref], lo, hi)
    at = hi - 6500
    need(result["gap"] <= 100)
    return {
        "shown": result["ok"],
        "first": result["first"] - at,
        "visible": result["visible"],
        "cleared": result["cleared"] - at if result["cleared"] else None,
        "gap": result["gap"],
    }


def process(row, k, t, old, n, users, info, hist, tally, hi, seen, lo, choices):
    feed = info[k if k in ("cap", "sale") else "list"]
    body = feed["raw"].encode()
    boards = int(t >= 0 or k not in ("cap", "sale"))
    z = (
        min(len(body), len(gzip.compress(body, compresslevel=6, mtime=0)))
        if boards
        else 0
    )
    result = {
        "sku": target(n),
        "new": int(n != old and target(n) is not None),
        "choices": choices,
        "reads": boards,
        "gzip": z,
        "cart": 0,
        "db": 0,
        "stale": 0,
        "shown": 0,
        "wrong": 0,
        "check": [],
    }
    for s in choices:
        units = amounts(n)[s]
        if k == "local":
            (item,) = row["local"]
            exact(item["sku"], s)
            hit = True
        else:
            item = next(users)
            card = row["cards"][s]
            if s not in seen:
                timed(card, lo, hi)
                lo = card[2]
                seen.add(s)
                check_pages({"card": card}, s, *units, 100000 if n == 1 else 105000)
            db = item["db"]
            hit, cached = check_db(db, k, s, lo, hi, t, units, card[1], hist, tally)
            result["check"].append([s, db["price"], db["history"], db["notified"]])
            lo = db["finish"]
            if cached:
                result["stale"] += int(db["price"] != sum(units))
            else:
                result["reads"] += 1
                result["gzip"] += card[1]["gzip"]
            result["db"] += int(hit)
        for name in ("cart", "decision", "screen"):
            exact(name in item, hit)
        if hit:
            result["gzip"] += evaluate_cart(item["cart"], s, units, lo, hi)
            result["cart"] += 1
            result["reads"] += 3
            lo = item["decision"]
            need(item["cart"][2] <= lo and lo + 900 < hi)
            result.update(outcome(item, s, lo, hi))
            result["wrong"] += int(s != target(n) or n == old or sum(units) != 100000)
    if k == "local":
        exact(len(row["local"]), len(choices))
    return result, lo


def check_native(row, t, n, old, lo, hi, info):
    choices = selected("cap", t, old, n) if t >= 0 else []
    body = info["cap"]["raw"].encode() if t >= 0 else b""
    result = {
        "sku": target(n),
        "new": int(n != old and target(n) is not None),
        "choices": choices,
        "reads": int(t >= 0),
        "gzip": min(len(body), len(gzip.compress(body, compresslevel=6, mtime=0))),
        "cart": 0,
        "db": 0,
        "stale": 0,
        "shown": 0,
        "wrong": 0,
        "check": [],
    }
    for s, item in zip(choices, row["native"], strict=True):
        exact(item["sku"], s)
        units = amounts(n)[s]
        result["gzip"] += evaluate_cart(item["cart"], s, units, lo, hi)
        result["cart"] += 1
        result["reads"] += 3
        lo = item["cart"][2]
        hit = sum(units) <= 100000 and sum(amounts(old)[s]) > 100000
        for field in ("decision", "screen"):
            exact(field in item, hit)
        if hit:
            need(lo <= item["decision"] and item["decision"] + 900 < hi)
            lo = item["decision"]
            result.update(outcome(item, s, lo, hi))
            result["wrong"] += int(s != target(n) or n == old or sum(units) != 100000)
    return result, lo


def verify(doc, again=False):
    exact(doc["writer"], "bell_repeat" if again else "bell")
    exact(doc["sources"], repeat.sources() if again else run.sources())
    exact(doc["upstream"], run.lab.UPSTREAM)
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(
        doc["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    digest = base.digest(json.dumps(run.profiles(), separators=(",", ":")).encode())
    exact(
        doc["pricebuddy"],
        {
            "profiles": digest,
            "arms": list(MODES),
            "cache": 720,
            "laravel": "13.47.0",
            "php": "8.5.4",
        },
    )
    exact(doc["orders"], {"count": 0})
    exact(doc["servers"], ["1.12.2 (2025-03-05)"] * 6)
    for k in MODES:
        exact(doc["templates"][k], doc["templates"][MODES[0]])
        exact(
            sorted(doc["templates"][k].values()),
            sorted(["blank", *ALL, *[s + "-over" for s in ALL]]),
        )
    (case,) = doc["cases"]
    exact(case["plugin"], {"enabled": True, "theme": "ipsum"})
    exact(case["case"], "bell")
    denied = case["denied"]
    for key, code in {
        "cookie": 401,
        "logged": 403,
        "off": 404,
        "oversize": 401,
        "extra": 401,
        "auth": 401,
        "ended": 404,
    }.items():
        exact([denied[key]["code"], denied[key]["raw"]], [code, ""])
    wrong = denied["wrong"]
    # base.merchant sets a 2500 flat fee before enrolment and the first move.
    missing = {sku: [111000, 2500] for sku in ALL}
    del missing["LOC01"]
    exact(agent.parse(wrong["raw"].encode(), wrong["tag"]), missing)
    hist, tally = Counter(), Counter()
    epoch = case["epoch"]
    old = 0
    trace = {k: [] for k in MODES}
    queue = {k: [] for k in ("cap", "sale")}
    for t, (n, row) in enumerate(zip((0, *run.PLAN), case["reads"], strict=True), -1):
        at = epoch + t * 6500 if t >= 0 else 0
        hi = epoch + (t + 1) * 6500
        info = stage(row, t, n, old, at, hi)
        lo = row["snapshot"][2]
        users = iter(row["users"])
        seen = set()
        for k in MODES[t % 6 :] + MODES[: t % 6]:
            choices = selected(k, t, old, n)
            if again and k in queue and t >= 0:
                previous = selected(k, t - 1, 0, old) if t else []
                waiting = [s for s in queue[k] + previous if s not in choices]
                take = 2 - len(choices)
                choices += waiting[:take]
                queue[k] = waiting[take:]
            if again and k == "only":
                r, lo = check_native(row, t, n, old, lo, hi, info)
            else:
                r, lo = process(
                    row, k, t, old, n, users, info, hist, tally, hi, seen, lo, choices
                )
            trace[k].append(r)
        if again:
            exact(row["backlog"], queue if t >= 0 else {})
        exact(list(users), [])
        need(set(row["cards"]) == seen)
        if t >= 0:
            reference = row["truth"][1]
            for item in row["users"] + row["local"] + row.get("native", []):
                if "cart" not in item:
                    continue
                current = item["cart"][1]
                exact(current["sizes"][:2], reference["sizes"][:2])
                if current["after"]["sku"] == reference["after"]["sku"]:
                    exact(current["after"], reference["after"])
                    exact(current["sizes"], reference["sizes"])
        need(lo <= row["finished"] < hi <= case["cutoff"] * 1000)
        if t < 0:
            need(row["finished"] <= case["revoked"] < epoch)
        old = n
    return trace


def totals(series):
    return {
        key: sum(x[key] for x in series)
        for key in ("new", "reads", "gzip", "db", "stale", "cart", "shown", "wrong")
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh", type=Path)
    p.add_argument("--repeat", action="store_true")
    options = p.parse_args()
    for k, values in verify(
        load(options.fresh, options.repeat), options.repeat
    ).items():
        print(k, totals(values[1:]), totals(values[:1]))
