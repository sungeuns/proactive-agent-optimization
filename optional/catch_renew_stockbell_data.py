"""Replay public availability reports. No client records, inferred sales or alerts."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from decimal import Decimal
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_queueonce_data as archive
from . import catch_renew_unseen as unseen

ROOT = archive.ROOT
PLAN = ROOT / "research/catch-renew-stockbell-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-stockbell-data.json"
PIN = "9dfb15759dd4f0dcd4ba5bbecd618d74b243c10b21952fe11049ee64b895aa43"
ext = archive.notices.ext
GAP, OFF, MAYBE, ON = -2, -1, 0, 1
ABSENT = (GAP, 0)
MARKETS = ("wool", "colesSpring", "colesDaily", "colesLate")
TYPES = ("Unleaded", "Diesel", "Other")
WAIT = (1, 3, 7, 14)
MINUTES = (5, 60, 1440)
METHODS = (
    "price",
    "priceRow",
    "priceCheck",
    "priceRowCheck",
    "anyGap",
    "maskedRow",
    "seenOff",
    "confirmed",
)
DAY = 1440
HIDDEN = (1, 2, 3)


def check(ok):
    if not ok:
        raise ValueError("inconsistent availability evidence")


def digest(raw):
    return sha256(raw).hexdigest()


def encode(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":")).encode()


def tally(keys):
    return Counter(dict.fromkeys(keys.split(), 0))


def files():
    manifest = ext.MANIFEST.read_bytes()
    check(digest(manifest) == ext.INPUT_SHA)
    old = json.loads(manifest)["files"]
    extra = json.loads(unseen.OUT.read_bytes())
    check(unseen.sha(unseen.encode(extra)) == unseen.RESULT)
    notice = archive.retail_files()

    def meta(rec, folder):
        day = rec["day"]
        return {
            "day": day,
            "file": folder + "/" + rec.get("file", f"coles-{day}.zst.part"),
            "url": rec["url"],
            "sha256": rec["sha256"],
        }

    wool = [
        meta(v, "renew-external") for v in old if v["day"] in ext.GROUPS["extension"][0]
    ]
    daily = [meta(v, "renew-external") for v in old if v["day"] in ext.LATER]
    daily.extend(
        meta(v, "renew-unseen") for v in extra["inputs"] if v["day"] <= ext.LATER[-1]
    )
    return {
        "wool": wool,
        "colesSpring": [meta(v, "renew-notice") for v in notice["supplement"]],
        "colesDaily": sorted(daily, key=lambda r: r["day"]),
        "colesLate": [meta(v, "renew-notice") for v in notice["schedule"]],
    }


def fields(record, wool):
    if wool:
        key = record.get("productId")
        if type(key) is not str or not key:
            return None
        price = record.get("price")
        price = price if type(price) is int and price > 0 else 0
        state = (record.get("inStoreAvailabilityInfo") or {}).get("status")
        flag = record.get("isAvailable")
        if state == "UNAVAILABLE" and flag is False:
            return key, (OFF, price)
        if state == "IN_STOCK" and flag is True:
            return key, (ON, price)
        return key, (MAYBE, price)
    item, size = record.get("id"), record.get("size")
    if type(item) is not int or item <= 0 or type(size) is not str or not size.strip():
        return None
    price = ext.cents((record.get("pricing") or {}).get("now")) or 0
    flag = record.get("availability")
    state = MAYBE
    if type(flag) is bool and record.get("availabilityType") == "InStoreAndOnline":
        state = ON if flag else OFF
    return (item, size), (state, price)


def panel(root, meta, wool, stores, audits):
    from compression import zstd

    blob = (root / meta["file"]).read_bytes()
    check(len(blob) <= ext.RANGE and digest(blob) == meta["sha256"])
    bound = 48 * 1024 * 1024
    raw = zstd.ZstdDecompressor().decompress(blob, max_length=bound)
    check(len(raw) < bound)
    lines = raw.split(b"\n")[:-1]
    plans = {s: {} for s in stores}
    for line in lines:
        r = json.loads(line, parse_float=Decimal)
        store = r.get("store")
        if store not in plans:
            continue
        group, a = plans[store], audits[store]
        a["rows"] += 1
        value = fields(r, wool)
        if value is None:
            a["badKey"] += 1
            continue
        k, v = value
        if k in group:
            group[k] = (MAYBE, 0)
            a["duplicates"] += 1
        else:
            group[k] = v
    for store, group in plans.items():
        audits[store]["empty"] += not group
    return plans, len(lines)


def book():
    return {
        "full": tally("products returns priceHits maskedUncertain"),
        "hidden": {
            str(t): tally("available fresh fromOff fromOffFresh lateSingle split")
            for t in HIDDEN
        },
        "audits": tally(
            "products seen missing unknown unavailable available offPriced onNoPrice"
        ),
        "policies": {
            k: tally("sent hit contradicted uncertain absent offNow") for k in METHODS
        },
        "events": tally(
            "returns distinct repeats onlyOne repeatedItems noAmount same cheaper higher noPrior priorOffPrice sameOffPrice lowerThanOff"
        ),
        "cooldown": Counter({str(t): 0 for t in WAIT}),
        "next": tally("yes no unknown censored samePrice"),
        "end": tally("off lost censored off1d off3d off7d followDays"),
    }


def assess(out, observations, days, *, full=False):
    """From the first observed row, including subsequent unobserved panels."""
    a, p, e, cd, follow, end = (
        out[k] for k in ("audits", "policies", "events", "cooldown", "next", "end")
    )
    prev = last = GAP
    amount = anchor = 0
    visits = 0
    sent = {}
    a["products"] += 1
    if full:
        out["full"]["products"] += 1
    known = 0
    for i, (state, now) in enumerate(observations):
        if state == ON and now:
            for width in HIDDEN:
                if known <= width:
                    break
                z = out["hidden"][str(width)]
                z["available"] += 1
                z["fresh"] += prev == OFF
                if observations[i - width - 1][0] == OFF:
                    z["fromOff"] += 1
                    z["fromOffFresh"] += prev == OFF
                    interrupted = any(
                        observations[j][0] == ON and observations[j + 1][0] == OFF
                        for j in range(i - width, i - 1)
                    )
                    z["split"] += interrupted
                    z["lateSingle"] += not interrupted and prev == ON
        known = known + 1 if state in (ON, OFF) else 0
        if state == GAP:
            a["missing"] += 1
            prev, amount = state, now
            continue
        a["seen"] += 1
        if state == ON:
            a["available"] += 1
            a["onNoPrice"] += not now
        elif state == OFF:
            a["unavailable"] += 1
            a["offPriced"] += bool(now)
        else:
            a["unknown"] += 1
        if prev == OFF and state == ON and not now:
            e["noAmount"] += 1
        if i and now and (not amount or (state == ON and prev != ON)):
            success = prev == OFF and state == ON
            if success:
                category = "hit"
            elif state == OFF or prev == ON:
                category = "contradicted"
            else:
                category = "uncertain"
            notify = []
            if not amount:
                notify.append("price")
                if prev != GAP:
                    notify.append("priceRow")
                if state == ON:
                    notify.append("priceCheck")
                    if prev != GAP:
                        notify.append("priceRowCheck")
            if state == ON and (prev != ON or not amount):
                notify.append("anyGap")
                if prev != GAP:
                    notify.append("maskedRow")
                    if full and not success:
                        out["full"]["maskedUncertain"] += 1
                if last == OFF:
                    notify.append("seenOff")
                if success:
                    notify.append("confirmed")
            for name in notify:
                z = p[name]
                z["sent"] += 1
                z[category] += 1
                z["absent"] += prev == GAP
                z["offNow"] += state == OFF
            if success:
                visits += 1
                e["returns"] += 1
                e["priorOffPrice"] += amount > 0
                e["sameOffPrice"] += amount == now
                e["lowerThanOff"] += amount > now
                if full:
                    out["full"]["returns"] += 1
                    out["full"]["priceHits"] += not amount
                e[
                    "noPrior"
                    if not anchor
                    else "same"
                    if anchor == now
                    else "higher"
                    if now > anchor
                    else "cheaper"
                ] += 1
                for period in WAIT:
                    if period not in sent or days[i] - sent[period] >= period:
                        sent[period] = days[i]
                        cd[str(period)] += 1
                if i + 1 == len(observations):
                    follow["censored"] += 1
                else:
                    after, price = observations[i + 1]
                    follow[
                        "yes" if after == ON else "no" if after == OFF else "unknown"
                    ] += 1
                    follow["samePrice"] += after == ON and price == now
                j = i + 1
                while j < len(observations) and observations[j][0] == ON:
                    j += 1
                if j == len(observations):
                    end["censored"] += 1
                elif observations[j][0] == OFF:
                    end["off"] += 1
                    elapsed = days[j] - days[i]
                    end["followDays"] += elapsed
                    for bound in (1, 3, 7):
                        end[f"off{bound}d"] += elapsed <= bound
                else:
                    end["lost"] += 1
        if state in (OFF, ON):
            last = state
        if state == ON and now:
            anchor = now
        prev, amount = state, now
    if visits:
        e["distinct"] += 1
        e["repeats"] += visits - 1
        e["onlyOne" if visits == 1 else "repeatedItems"] += 1


def retail(root, name, inputs):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    audits = {s: tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(v["day"]).toordinal() for v in inputs]
    check(days == sorted(set(days)))
    histories = {s: {} for s in stores}
    total = 0
    for i, entry in enumerate(inputs):
        tables, n = panel(root, entry, wool, stores, audits)
        total += n
        for s, table in tables.items():
            for k, value in table.items():
                if k not in histories[s]:
                    histories[s][k] = (i, [ABSENT] * (len(days) - i))
                start, seq = histories[s][k]
                seq[i - start] = value
    result = {}
    for s, records in histories.items():
        out = book()
        for start, seq in records.values():
            assess(
                out,
                seq,
                days[start:],
                full=start == 0 and seq.count(ABSENT) == audits[s]["empty"],
            )
        result[str(s)] = {"input": audits[s], **out}
    return {"panels": len(days), "lines": total, "stores": result}


def phases(length, remaining, period):
    # First poll at offset x after the return. Previous poll must see OFF.
    return max(0, min(remaining, period) - max(0, period - length))


def gas_book():
    return {
        "audit": tally(
            "input duplicates valid unavailable outside conflicts conflictRows"
        ),
        "events": tally(
            "products returns distinct repeats uncertain noPrior cheaper same higher short5 short60 short1440 another lost censored next5 next60 next1440 firstEdit"
        ),
        "cooldown": Counter({str(t): 0 for t in WAIT}),
        "periodic": {str(t): tally("stock samePrice") for t in MINUTES},
    }


def gas_run(out, rows, horizon):
    e = out["events"]
    e["products"] += 1
    start = None
    prev = anchor = seen = 0
    sent = {}
    for i, (minute, price) in enumerate(rows):
        if price == 0 and start is None:
            start = minute
        if price is None:
            start = None
        if price:
            if prev is None:
                e["uncertain"] += 1
            if start is not None:
                length = minute - start
                seen += 1
                e["returns"] += 1
                e[
                    "noPrior"
                    if not anchor
                    else "same"
                    if anchor == price
                    else "higher"
                    if price > anchor
                    else "cheaper"
                ] += 1
                for period in WAIT:
                    if period not in sent or minute - sent[period] >= period * DAY:
                        sent[period] = minute
                        out["cooldown"][str(period)] += 1
                j = i + 1
                edit = None
                while j < len(rows) and rows[j][1]:
                    if rows[j][1] != price and edit is None:
                        edit = rows[j][0]
                    j += 1
                if j == len(rows):
                    end = horizon
                    e["censored"] += 1
                else:
                    end, after = rows[j]
                    e["another" if after == 0 else "lost"] += 1
                    if after == 0:
                        for width in MINUTES:
                            e[f"next{width}"] += end - minute <= width
                check(length > 0 and end > minute)
                e["firstEdit"] += edit is not None
                for width in MINUTES:
                    e[f"short{width}"] += length < width
                    z = out["periodic"][str(width)]
                    z["stock"] += phases(length, end - minute, width)
                    z["samePrice"] += phases(
                        length, (edit if edit is not None else end) - minute, width
                    )
            start = None
            anchor = price
        prev = price
    e["distinct"] += seen > 0
    e["repeats"] += max(0, seen - 1)


def fuel(root):
    series = defaultdict(list)
    rows = 0
    for n, m in enumerate(archive.cross.qld.sources()["files"], 1):
        src = root / "cross-market" / archive.cross.qld.path(n).name
        check(
            src.stat().st_size == m["size"] and digest(src.read_bytes()) == m["sha256"]
        )
        with src.open(encoding="utf-8-sig", newline="") as fh:
            for rec in csv.DictReader(fh):
                key = rec["Fuel_Type"]
                check(key and rec["SiteId"].isdigit() and rec["Price"].isdigit())
                series[key, int(rec["SiteId"])].append(
                    (archive.cross.minute(rec["TransactionDateutc"]), int(rec["Price"]))
                )
                rows += 1
    out = {k: gas_book() for k in TYPES}
    horizon = 365 * DAY - 600
    for (kind, _), trace in series.items():
        dest = out[kind if kind in TYPES[:2] else "Other"]
        points = archive.timeline(trace, dest["audit"])
        check(points[-1][0] < horizon)
        gas_run(dest, points, horizon)
    return {"rows": rows, "groups": out}


def sources():
    src = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(src.count(tag) == 1)
    return {
        "script": digest(src.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "extension": digest(
            PLAN.with_name("catch-renew-stockbell-data-extension.ko.md").read_bytes()
        ),
        "parsers": {
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (
                archive,
                archive.cross,
                archive.cross.qld,
                archive.notices,
                ext,
                unseen,
            )
        },
        "retail": {
            "files": files(),
            "credit": "libre.net.au, CC0 raw Woolworths and Coles archive prefixes",
            "terms": "https://libre.net.au/",
            "length": ext.RANGE,
            "changes": "Offline status and price recovery analysis, channel and item identities kept separate.",
        },
        "fuel": archive.cross.qld.sources()
        | {
            "changes": "Separate explicit 9999 interruptions, detect return to an ordinary price, simulate periodic checks."
        },
    }


def raw(root):
    src = sources()
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        jobs = {
            k: pool.submit(retail, root, k, src["retail"]["files"][k]) for k in MARKETS
        }
        gas = pool.submit(fuel, root)
        return {
            "sources": src,
            "retail": {k: job.result() for k, job in jobs.items()},
            "fuel": gas.result(),
        }


def natural(mapping):
    for value in mapping.values():
        if isinstance(value, dict):
            natural(value)
        else:
            check(type(value) is int and value >= 0)


def common(group):
    e = group["events"]
    n = e["returns"]
    check(
        e["distinct"] + e["repeats"]
        == n
        == sum(e[k] for k in ("same", "higher", "cheaper", "noPrior"))
    )
    upper = n
    for period in WAIT:
        count = group["cooldown"][str(period)]
        check(e["distinct"] <= count <= upper)
        upper = count
    return n


def verify_shop(group, panels):
    n = common(group)
    info, a, p, e, z, b, full = (
        group[k]
        for k in ("input", "audits", "policies", "events", "next", "end", "full")
    )
    check(info["rows"] == info["duplicates"] + info["badKey"] + a["seen"])
    check(a["seen"] == a["unknown"] + a["available"] + a["unavailable"])
    check(
        a["seen"] + a["missing"] <= a["products"] * panels and info["empty"] <= panels
    )
    check(a["offPriced"] <= a["unavailable"] and a["onNoPrice"] <= a["available"])
    check(e["distinct"] == e["onlyOne"] + e["repeatedItems"] <= a["products"])
    check(
        e["sameOffPrice"] + e["lowerThanOff"]
        <= e["priorOffPrice"]
        <= n
        <= min(a["unavailable"], a["available"])
    )
    check(
        z["samePrice"] <= z["yes"]
        and n == z["yes"] + z["no"] + z["unknown"] + z["censored"]
    )
    check(
        n == b["off"] + b["lost"] + b["censored"]
        and b["off1d"] <= b["off3d"] <= b["off7d"] <= b["off"] <= b["followDays"]
    )
    check(p.keys() == set(METHODS))
    for name, v in p.items():
        check(v["sent"] == v["hit"] + v["contradicted"] + v["uncertain"])
        check(v["absent"] <= v["sent"] and v["offNow"] <= v["contradicted"])
        check(v["hit"] == n - (e["priorOffPrice"] if name.startswith("price") else 0))
    check(
        p["confirmed"]["sent"] == n and p["priceRowCheck"]["sent"] <= p["price"]["sent"]
    )
    check(p["anyGap"]["sent"] == p["maskedRow"]["sent"] + p["anyGap"]["absent"])
    check(p["seenOff"]["sent"] <= p["anyGap"]["sent"])
    check(
        full["priceHits"] <= full["returns"] <= n and full["products"] <= a["products"]
    )
    for t in HIDDEN:
        h = group["hidden"][str(t)]
        check(h["fromOffFresh"] <= h["fromOff"] <= h["available"])
        check(h["fromOffFresh"] <= h["fresh"] <= min(n, h["available"]))
        check(h["split"] + h["lateSingle"] <= h["fromOff"])
        if t == 1:
            check(
                h["split"] == 0 and h["lateSingle"] + h["fromOffFresh"] == h["fromOff"]
            )


def verify(doc):
    check(sources() == doc["sources"] and doc["retail"].keys() == set(MARKETS))
    natural(doc["retail"])
    for name, g in doc["retail"].items():
        check(g["panels"] == len(doc["sources"]["retail"]["files"][name]))
        check(
            g["stores"].keys() == ({"1002", "1003"} if name == "wool" else {"0", "205"})
        )
        check(g["lines"] >= sum(h["input"]["rows"] for h in g["stores"].values()))
        for v in g["stores"].values():
            verify_shop(v, g["panels"])
    f = doc["fuel"]
    natural(f)
    check(
        f["groups"].keys() == set(TYPES)
        and f["rows"] == sum(g["audit"]["input"] for g in f["groups"].values())
    )
    for g in f["groups"].values():
        n = common(g)
        a = g["audit"]
        e = g["events"]
        check(
            a["input"]
            == sum(
                a[k]
                for k in (
                    "valid",
                    "outside",
                    "unavailable",
                    "duplicates",
                    "conflictRows",
                )
            )
        )
        check(n == e["another"] + e["lost"] + e["censored"] <= a["unavailable"])
        check(e["short5"] <= e["short60"] <= e["short1440"] <= n)
        check(e["next5"] <= e["next60"] <= e["next1440"] <= e["another"])
        for width in MINUTES:
            p = g["periodic"][str(width)]
            check(p["samePrice"] <= p["stock"] <= width * n)


def read():
    blob = OUT.read_bytes()
    check(digest(blob) == PIN)
    doc = json.loads(blob)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for name, g in doc["retail"].items():
        for key, v in g["stores"].items():
            print(
                name,
                key,
                "returns",
                v["events"]["returns"],
                "blank-price hits",
                v["policies"]["price"]["hit"],
                "unknown to ready",
                v["policies"]["anyGap"]["uncertain"],
            )
    for name, v in doc["fuel"]["groups"].items():
        print(
            name,
            "returns",
            v["events"]["returns"],
            "hourly expected",
            round(v["periodic"]["60"]["stock"] / 60, 2),
        )


if __name__ == "__main__":
    main()
