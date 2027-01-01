"""Rebuild all four display choices from actual public lists, pages, receipts and frames."""

import base64
import json
import zlib

from . import catch_renew as r

need, exact, echo, SKUS, renew = r.need, r.exact, r.echo, r.SKUS, r.renew


def check_items(doc, prior, tag, expected, lo, hi):
    for name, bill in zip(SKUS, doc[tag], strict=True):
        unit = r.prev.unit(name) if name in expected else 120000
        if unit < 120000:
            r.shop.receipt(bill, name, unit, 96000, lo, hi)
        else:
            need(lo <= bill["start"] <= bill["end"] <= hi)
            exact(
                bill,
                {
                    "start": bill["start"],
                    "end": bill["end"],
                    "sku": name,
                    "qty": 1,
                    "unit": 120000,
                    "stored": 120000,
                    "regular": 120000,
                    "fee": 0,
                    "total": 120000,
                    "on_sale": False,
                },
            )
        if prior:
            exact(prior[name]["unit"], unit)


def wire(doc):
    t = doc["t"]
    ids = doc["ids"]
    tokens = set()
    checkpoint = None
    out = {}
    specs = [("initial", t - 11000, SKUS[4:])]
    if doc["sample"]:
        specs.append(("middle", t - 7000, SKUS[4:6]))
    specs.extend([("first", t, SKUS), ("last", t, SKUS)])
    low = 0
    for (tag, at, active), row in zip(specs, doc["log"], strict=True):
        v = doc[tag]
        exact((v["raw"], v["attempts"]), (row["raw"], 1))
        exact((row["state"], row["route"], len(row["origin"])), ("DIRECT", "direct", 1))
        exact(r.study.wire(row, ids, tokens), (True, True))
        need(
            max(low, at)
            <= v["start"]
            <= row["start"]
            <= row["end"]
            <= v["end"]
            < at + 1000
        )
        low = v["end"]
        current = echo.Read(
            r.STORE, tuple(sorted(ids.items())), v["start"], low, 1, v["raw"].encode()
        )
        items = echo.fare.snapshot(ids, current.raw)
        exact(sorted(items), SKUS)
        for x in r.w.read(current.raw):
            name = x["sku"]
            actual = items[name]
            if name in active:
                start = (
                    t - 3000 if at == t and name in SKUS[:2] + SKUS[4:6] else t - 18000
                )
                exact(
                    actual,
                    {
                        "status": "timed",
                        "sku": name,
                        "unit": r.prev.unit(name),
                        "fee": 4000,
                        "start_ms": start,
                        "end_ms": t + 10000,
                    },
                )
            else:
                exact(
                    actual,
                    {"status": "no_discount", "sku": name, "unit": 120000, "fee": None},
                )
            extra = x["extensions"].get(renew.EXT)
            expected = checkpoint["regular"].get(name) if at == t else None
            if expected is not None:
                exact(extra, expected)
            else:
                need(extra in (None, {}, []))
        if at < t:
            checkpoint = renew.observe(
                current,
                store=r.STORE,
                now_ms=low,
                origin_current=True,
                previous=checkpoint,
            )
        out[tag] = current, items
    return out


def verify(doc):
    exact(doc["sources"], r.sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and type(doc["sample"]) is bool)
    t = r.w.num(doc["t"])
    exact(sorted(doc["ids"]), SKUS)
    exact(doc["reset"], {n: doc["ids"][n] for n in SKUS[-2:]})
    exact(doc["refused"], [False, False, False])
    for tag, edge, names, due, lo, hi in [
        ("activated", "start", SKUS[4:], t - 18000, t - 16800, t - 12000),
        ("closed", "end", SKUS, t + 10000, t + 10500, t + 16000),
    ]:
        for n, row in zip(names, doc[tag], strict=True):
            exact(row, {"sku": n, "edge": edge, "due_ms": due, "at": row["at"]})
            need(lo <= row["at"] < hi)
    reads = wire(doc)
    earlier, items = reads["initial"]
    check_items(doc, items, "cart_initial", SKUS[4:], earlier.observed_ms, t - 9000)
    middle = reads.get("middle")
    check_items(
        doc,
        middle[1] if middle else None,
        "cart_middle",
        SKUS[4:6],
        middle[0].observed_ms if middle else t - 7000,
        t - 2800,
    )
    first, _ = reads["first"]
    last, final = reads["last"]
    truth = sorted(
        {
            b["sku"]
            for tag in ("cart_initial", "cart_middle")
            for b in doc[tag]
            if not b["on_sale"]
        }
    )
    exact(truth, SKUS[:4] + SKUS[-2:])
    check_items(doc, final, "bills", SKUS, first.observed_ms, last.requested_ms)
    check_items(doc, final, "oracle", SKUS, doc["now"], t + 3000)
    need(
        t - 2800 <= doc["html_ms"][0] <= doc["html_ms"][1] < t
        and last.observed_ms <= doc["now"] < t + 1000
    )
    exact(doc["choices"], r.choices(t, first, earlier, doc["html"]))
    exact(
        doc["choices"],
        {
            "html": SKUS,
            "prior": SKUS[:4],
            "dates": SKUS[:2] + SKUS[4:6],
            "regular": truth if doc["sample"] else SKUS[:4],
        },
    )
    for n, b in zip(SKUS, doc["bills"], strict=True):
        exact(
            doc["entries"][n],
            {
                "bill": r.live.quote(b),
                "verified": {
                    "sku": n,
                    "status": "verified",
                    "total": b["total"],
                    "announced_end_ms": None,
                    "until_ms": t + 5901,
                },
                "guard": {"status": "current", "until_ms": t + 5901},
            },
        )
    exact(doc["review"], r.review(doc, first, last))
    return grade(doc, truth)


def grade(doc, truth):
    t = doc["t"]
    exact(
        r.lab.digest(r.w.encode(doc["templates"]).encode()),
        "8cab36f7194471ff14d50c98091a3ed2ab943e19f23f8d3f6e571f2c6a752a15",
    )
    images = {v for n in SKUS for v in doc["templates"][n].values()}
    need(images == set(doc["images"]) and len(images) == 17)
    for digest, raw in doc["images"].items():
        exact(
            r.lab.digest(zlib.decompress(base64.b64decode(raw, validate=True))), digest
        )
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    exact(sorted(frames), SKUS)
    answer = {}
    for lane in r.MODES:
        shown = []
        delays = []
        durations = []
        gaps = []
        for n, b in zip(SKUS, doc["oracle"], strict=True):
            exact(sorted(frames[n]), sorted(r.MODES))
            record = frames[n][lane]
            q = r.screen.grade(record, t, t + 5000)
            if not q["covered"] or q["unknown"] or q["wrong"]:
                raise ValueError((n, lane, q))
            gaps.append(q["gap_ms"])
            if n not in doc["choices"][lane]:
                need(not q["shown"] and not q["sends"])
                continue
            a = doc["review"][n]
            need(a["status"] == "matched" and a["total"] == b["total"])
            need(q["timely"] and q["first_ms"] < 1000)
            need(
                doc["now"]
                <= record["sends"][0][0]
                < min(t + 1000, a["start_before_ms"])
            )
            need(record["sends"][0][2] <= b["start"])
            shown.append(n)
            delays.append(q["first_ms"])
            durations.append(q["ms"])
        exact(shown, doc["choices"][lane])
        answer[lane] = {
            "hits": len(set(shown) & set(truth)),
            "extra": len(set(shown) - set(truth)),
            "miss": len(set(truth) - set(shown)),
            "first_ms": [min(delays), max(delays)],
            "dwell_ms": [min(durations), max(durations)],
            "gap_ms": max(gaps),
        }
    return answer
