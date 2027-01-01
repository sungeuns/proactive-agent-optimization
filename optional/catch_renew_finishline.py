"""Document generation and independent verification of a timed local shop trial."""

import hashlib
import json
from pathlib import Path

from . import catch_renew_shelfstart_woo as ref

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "results/measured/catch-renew-finishline.json"
APP = "OfferWatch-CartChecks.pyz"
METHODS = (
    "current-html",
    "current-json",
    "history-html",
    "history-json",
    "wait-json",
    "serial-json",
)
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
LIMIT = 2000


def need(ok):
    if not ok:
        raise ValueError("Unexpected timed cart trial record")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def rows(frame, zone, rev):
    result = []
    p = frame["public"]
    for sku in ref.SKU:
        price, ok = p["items"][sku][1:3]
        rate = p["rates"][zone]
        t = p["at"]
        if rev < 3:
            cart = frame["carts"][zone][sku]
            ok = cart["status"] == 201
            if ok:
                price, rate = cart["unit"], cart["shipping"] + cart["fee"]
            t = cart["finished"]
        result.append(["Lab", sku, zone, rev, t, price, rate, int(ok), t + 30000])
    return result


def csv(table):
    return "".join(",".join(map(str, r)) + "\n" for r in table)


def payload(frames, zone, method):
    table = [HEADER.split(",")]
    if not method.startswith("current"):
        table += rows(frames[1], zone, 2)
    table += rows(frames[2], zone, 3)
    if method.endswith("html"):
        doc = (
            "<table>"
            + "".join(
                "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
                for row in table
            )
            + "</table>"
        )
    else:
        doc = json.dumps(table, separators=(",", ":"))
    return doc, csv(table)


RACE = PATH.with_name("catch-renew-finishline-race.json")
FAST = ("fresh", "targeted", "public", "loop")
PINS = {
    "finishline-plan.ko.md": "00d38a94d78817d620df64273323aebd63235727211888e8e9ff3c0f56974470",
    "finishline-race-plan.ko.md": "1a127ebb23cced623196b72f8d647787a12552ddc87aa56256c04deda692e60c",
}


def reference(frames, name, previous):
    need(len(frames) == 3)
    tables = ref.catalog()
    for i, row in enumerate(frames):
        hold = (None, "OW-C", "OW-D")[i] if name == "reserved" else None
        extra = (None, "OW-B", "OW-A")[i] if name == "fee" else None
        p = row["public"]
        need(previous <= row["state"]["at"] <= p["at"])
        ref.same(row["state"]["counts"], [2, 2, int(bool(hold))], "holds")
        ref.same(p["items"], tables[i][1], "fixture")
        ref.same(p["held"], {k: int(k == hold) for k in ref.SKU}, "held")
        ref.same(p["rates"], {"04524": 4000, "63122": 4000 + int(i == 1)}, "rates")
        need(set(row["carts"]) == set(ref.ZONE))
        for z, carts in row["carts"].items():
            need(set(carts) == set(ref.SKU))
            for k, cart in carts.items():
                ref.validate_cart(cart, p, z, k, int(k == extra))
                previous = max(previous, cart["finished"])
    return previous


def truth(frames, z):
    return {
        k: frames[2]["carts"][z][k]["total"]
        for k in ref.SKU
        if frames[2]["carts"][z][k].get("total", ref.CAP + 1) <= ref.CAP
        and any(x["carts"][z][k].get("total", 0) > ref.CAP for x in frames[:2])
    }


def longest(samples, cut):
    best = 0
    for run in samples:
        a = None
        last = -1
        for t in run:
            need(type(t) is int and t > last)
            if t >= cut:
                break
            if a is None or t - last > 100:
                a = t
            best = max(best, t - a)
            last = t
    return best


def cart_equal(observed, oracle):
    for k in ("started", "finished"):
        need(type(observed[k]) is int)
    ref.same(
        observed,
        {**oracle, "started": observed["started"], "finished": observed["finished"]},
        "bill differs",
    )


def verify_batches(m, rec, zone, oracle, eligible):
    if m not in FAST[1:]:
        need("batches" not in rec)
        return {}
    results = {}
    skus = eligible if m == "targeted" else list(ref.SKU)
    cut = (len(skus) + 1) // 2
    packs = rec["batches"]
    need([p["keys"] for p in packs] == [skus[:cut], skus[cut:]])
    for pack in packs:
        data = pack["data"]
        need(data["outer"] == (None if m == "loop" else 207))
        need(len(data["rows"]) == len(pack["keys"]) * 2)
        need(
            rec["inspect"]
            <= pack["start"]
            <= data["started"]
            <= data["finished"]
            <= pack["end"]
        )
        for i, sku in enumerate(pack["keys"]):
            row, empty = data["rows"][2 * i : 2 * i + 2]
            need(empty == {"cleared": True, "status": 200})
            c = oracle[sku]
            expected = (
                {"status": 400, "error": c["error"]}
                if c["status"] == 400
                else {
                    "status": 201,
                    "items": [[sku, ref.IDS[sku], 1]],
                    "zone": zone,
                    "costs": [c[k] for k in ("unit", "shipping", "fee", "total")],
                }
            )
            ref.same(row, expected, "group cart")
            results[sku] = pack
    return results


def verify_one(row, method, frames, z, last):
    limit = 1400 if method in FAST else 2000
    doc, _ = payload(frames, z, method)
    need(
        row["method"] == method
        and row["sha"] == sha(doc.encode())
        and row["bytes"] == len(doc)
    )
    p = row["page"]
    start = p["start"]
    need(last <= start <= p["parsed"] <= row["inspect"] + 1)
    need(row["inspect"] <= row["returned"] <= p["ready"] + 1)
    need(
        p["ready"] <= p["finished"]
        and p["end"] >= start + limit - 42
        and p["blank"] is True
    )
    oracle = frames[2]["carts"][z]
    now = frames[2]["public"]
    targets = truth(frames, z)
    past = frames[: 1 if method.startswith("current") else 2]
    selected = []
    for k in ref.SKU:
        total = now["items"][k][1] + now["rates"][z]
        if (
            total <= ref.CAP
            and now["items"][k][2]
            and any(x["carts"][z][k].get("total", 0) > ref.CAP for x in past)
        ):
            selected.append(
                {"sku": k, "revision": 3, "until": start + limit, "total": total}
            )
    ref.same(row["checked"], {"status": "check", "items": selected}, "agent output")
    candidates = [x["sku"] for x in selected]
    batches = verify_batches(method, row, z, oracle, candidates)
    checks = row["live"]
    calls = p["calls"]
    need(len(calls) == len(checks) and {a[0] for a in calls} == set(checks))
    need(sorted(checks) == candidates[: len(checks)])
    for k, b, e, s, v in calls:
        a, c, d = checks[k]
        need(p["ready"] <= b <= e <= p["finished"] and b <= a + 1 and a <= d <= e + 1)
        need(b < start + limit - 1000 and (c["status"], c.get("total")) == (s, v))
        cart_equal(c, oracle[k])
        if batches:
            pack = batches[k]
            need(pack["end"] <= d)
            need(
                [c["started"], c["finished"]]
                == [pack["data"][t] for t in ("started", "finished")]
            )
        else:
            need(a <= c["started"] <= c["finished"] <= d)
        need(
            sum(bb <= b < ee for _, bb, ee, _, _ in calls)
            <= (1 if method == "serial-json" else 2)
        )
    need(
        p["result"] == [[k, "drawn" if k in p["draw"] else "hold"] for k in candidates]
    )
    for k, t in p["draw"].items():
        need(
            k in checks
            and checks[k][1].get("total")
            == next(x["total"] for x in selected if x["sku"] == k)
        )
        need(checks[k][2] <= t + 1 and t < start + limit - 1000)
        if method == "wait-json":
            need(t >= max(x[2] for x in calls))
    seen = {}
    for line, samples in p["visible"].items():
        k, t = line.split(" · ")
        amount = int(t.removesuffix("원"))
        need(k in p["draw"] and line == f"{k} · {amount}원")
        need(k not in seen and len(samples) == 1)
        need(
            p["draw"][k] - start <= samples[0][0] <= samples[0][-1] <= p["end"] - start
        )
        seen[k] = (amount, samples)
    need(set(seen) == set(p["draw"]))
    need(
        {line for _, lines in p["events"] for line in lines.split(",") if line}
        == set(p["visible"])
    )

    def right(cut):
        return [
            k
            for k, (amount, samples) in seen.items()
            if amount == targets.get(k) and longest(samples, cut) >= 1000
        ]

    correct = right(limit)
    wrong = sum(v != targets.get(k) for k, (v, _) in seen.items())
    cost = len(batches) if batches else len(calls)
    finish = max([p["finished"], *[pack["end"] for pack in batches.values()]])
    summary = {
        "zone": z,
        "eligible": len(targets),
        "correct": len(correct),
        "wrong": wrong,
        "brief": len(seen) - len(correct) - wrong,
        "candidates": len(selected),
        "calls": len(calls),
        "items": cost,
        "batches": len(row.get("batches", [])),
        "bytes": len(doc),
        "read_ms": p["ready"] - start,
        "done_ms": finish - start,
        "first_ms": min((v[1][0][0] for v in seen.values()), default=None),
        "last_ms": max((v[1][0][0] for v in seen.values()), default=None),
        "late_finish": int(finish >= start + limit),
        "late_removal": int(p["end"] >= start + limit),
        "by_1300": len(right(1300)),
        "by_1600": len(right(1600)) if limit >= 1600 else None,
        "hits": sorted(correct),
    }
    return max(p["end"], finish), summary


def validate(doc, race=False):
    methods = FAST if race else METHODS
    need(len(doc["runs"]) == 2 and doc["browser"] == "153.0.8010.12")
    out = {m: [] for m in methods}
    last = 0
    for rep, run in enumerate(doc["runs"]):
        ref.same(run["versions"], ref.VERSIONS, "versions")
        ref.same(run["ids"], ref.IDS, "SKU ids")
        need(run["end"] == [0, 0, 0])
        direction = -1 if rep else 1
        need(tuple(run["worlds"]) == ref.WORLD[::direction])
        for i, (name, w) in enumerate(run["worlds"].items()):
            last = reference(w["frames"], name, last)
            need(tuple(w["groups"]) == ref.ZONE[::direction])
            for j, (z, records) in enumerate(w["groups"].items()):
                offset = (i * 2 + j + (len(methods) // 2) * rep) % len(methods)
                order = methods[offset:] + methods[:offset]
                for row, m in zip(records, order, strict=True):
                    last, s = verify_one(row, m, w["frames"], z, last)
                    out[m].append({**s, "rep": rep, "world": name})
    return out


def totals(out):
    from statistics import median

    stats = {}
    for m, records in out.items():
        keys = (
            "eligible",
            "correct",
            "wrong",
            "brief",
            "candidates",
            "calls",
            "items",
            "batches",
            "bytes",
            "late_finish",
            "late_removal",
            "by_1300",
            "by_1600",
        )
        row = {k: sum(r[k] for r in records) for k in keys if records[0][k] is not None}
        for k in ("read_ms", "done_ms", "first_ms", "last_ms"):
            values = [r[k] for r in records if r[k] is not None]
            row[k] = median(values) if values else None
        stats[m] = row
    return stats


def archived(race=False):
    from .catch_renew_roster_kit import guarded

    path = RACE if race else PATH
    raw = path.read_bytes()
    need(
        sha(raw)
        == (
            "dd6325290abe110f54792c1b162ce322aed5db87a5766db473b906e1f17454c5"
            if race
            else "83c42d7dbd15bbb9722bda6c89fb687743585e2c37063baa5293c1d2aa558250"
        )
    )
    for label, digest in PINS.items():
        need(sha((ROOT / "research" / ("catch-renew-" + label)).read_bytes()) == digest)
    doc = json.loads(raw)
    harness = [
        "optional/catch_renew_finishline_browser.cjs",
        "optional/catch_renew_shelfstart_woo.php",
        "optional/catch_renew_shelfstart_woo_live.py",
        "tools/offerwatch_renew_finishline.js",
        "optional/catch_renew_finishline_live.py",
        "optional/woo/bootstrap.php",
    ]
    if race:
        harness += [
            "optional/catch_renew_finishline_native.php",
            "optional/catch_renew_finishline_race_live.py",
        ]
    expected = {Path(n).name: sha((ROOT / n).read_bytes()) for n in harness}
    expected[APP] = sha(guarded())
    need(doc["hashes"] == expected)
    return validate(doc, race)


if __name__ == "__main__":
    print(
        json.dumps(
            {k: totals(archived(i)) for i, k in enumerate(("single", "grouped"))},
            indent=2,
        )
    )
