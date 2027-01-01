"""Join Woo, OpenClaw, MCP, fresh cart read and independent pixel evidence."""

import base64
import hashlib
import json
import sys
import zlib
from collections import Counter
from itertools import pairwise

from . import catch_renew_chain_woo as woo
from .catch_renew_chain_woo import ROOT, digest, need, sequence

PLAN = "research/catch-renew-roundtrip"
SOURCES = [PLAN + p + ".ko.md" for p in ("-plan", "-matrix-plan", "-repeat-plan")] + [
    "optional/catch_renew_roundtrip.cjs",
    "optional/catch_renew_roundtrip_live.py",
    "optional/catch_renew_roundtrip_run.py",
    "optional/native_display.py",
    "optional/catch_finish_host.py",
    "tools/offerwatch_renew_roundtrip.js",
]
OUT = ROOT / "results/measured/catch-renew-roundtrip.json"
PIN = "d24ce2e9c02e6f71ab93b35aa7aafacd42e9e8658a5b5103aeadb514fefbe13f"
POLICIES = ("early", "wait", "public", "cart")
LANES = [[k, f] for k in POLICIES for f in ("html", "json")]
CASES = (
    "front",
    "back",
    "back",
    "front",
    "same",
    "held",
    "edit",
    "stock",
    "off",
    "late",
    "withdraw",
)
DUE = 2600


def sha(b):
    return hashlib.sha256(b).hexdigest()


def compact(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False)


def pixels(frames, price):
    start = prev = first = last = None
    duration = stale = unknown = other = 0
    for t, label in frames:
        need(type(t) is int and t >= 0 and (prev is None or t > prev))
        need(label in ("99000", "99001", "98000", "98001", "blank", "unknown"))
        unknown += label == "unknown"
        if label not in ("blank", "unknown"):
            if first is None:
                first = t
            last = t
            stale += int(t >= DUE)
            other += int(label != str(price))
        if label == str(price) and t < DUE:
            if start is None or t - prev > 100:
                start = t
            duration = max(duration, t - start)
        else:
            start = None
        prev = t
    return {
        "first": first,
        "last": last,
        "span": duration,
        "stale": stale,
        "wrong": other,
        "unknown": unknown,
    }


def calibrate(doc):
    need(set(doc["images"]) == {"blank", "99000", "99001", "98000", "98001"})
    raw = {}
    for k, v in doc["images"].items():
        data = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(data) == 620 * 170 * 4)
        raw[k] = data
    need(raw["blank"] == bytes(620 * 170 * 4) and len(set(raw.values())) == 5)
    need({sha(v): k for k, v in raw.items()} == doc["templates"])


def origin(d, unit, stock=True):
    woo.validate_listing(d["listing"], unit, 4000)
    woo.validate_cart(d["cart"], unit if stock else 0, 4000 if stock else 0)
    sequence(d["at"], d["listing"]["at"], d["cart"]["at"])


def take(log, *fields):
    row = next(log, None)
    need(row is not None and row[1:] == list(fields))
    return row[0]


def check_document(h, log, doc, rev, fmt, until, proof):
    raw = doc["html"] if fmt == "html" else compact(doc["offer"])
    meta = {**woo.SCOPE, "rev": rev, "shipping": doc["shipping"], "until": until}
    if proof != "absent":
        meta["previous"] = proof
    need(
        h["rev"] == rev
        and h["listing"] == sha(raw.encode())
        and h["meta"] == sha(compact(meta).encode())
    )
    need(h["bytes"] == len(raw.encode()) + len(compact(meta).encode()))
    at = take(log, "read", rev, h["listing"], h["meta"])
    sequence(h["at"], at, h["loaded"], h["done"])


def decision(kind, a, rule, spent, previous):
    if kind == "off" or (kind == "withdraw" and not a):
        return "off", False
    if spent:
        return "spent", False
    if rule in ("early", "wait"):
        if a != (rule == "early"):
            return "skip", False
    elif previous is None or previous <= 100000:
        return "same", False
    if kind == "late" and a:
        return "late", False
    if kind == "withdraw":
        return "off", True
    if kind in ("stock", "edit") and a:
        return "reject", True
    return "sent", True


def audit(doc, ordered=None):
    if ordered is None:
        ordered = doc
    need(doc["lanes"] == LANES and len(doc["logs"]) == len(LANES))
    need(
        doc["environment"]["openclaw"] == "2026.12.12"
        and doc["shop"]["woocommerce"] == "11.4.1"
    )
    calibrate(doc)
    origin(doc["initial"], 96000)
    logs = []
    ids = set()
    last = doc["initial"]["cart"]["at"]
    for i, d in enumerate(doc["logs"]):
        log = iter(d["activity"])
        started, kind, pid = next(log, (None, None, None))
        need(kind == "start" and type(pid) is int and pid > 0 and pid not in ids)
        ids.add(pid)
        h = d["enrolled"]
        sequence(doc["initial"]["cart"]["at"], started, h["at"])
        need(h["status"] == "enrolled")
        need(
            doc["initial"]["listing"]["html"] == ordered["initial"]["listing"]["html"]
            and doc["initial"]["listing"]["offer"]
            == ordered["initial"]["listing"]["offer"]
        )
        check_document(
            h, log, ordered["initial"]["listing"], 0, LANES[i][1], 0, "absent"
        )
        logs.append(log)
        last = max(last, h["done"])
    need(len(doc["events"]) == len(CASES) * 2)
    seen = {}
    series = []
    for rev, event in enumerate(doc["events"], 1):
        a = bool(rev % 2)
        if a:
            paid = [False] * len(LANES)
        kind = CASES[(rev - 1) // 2]
        need(
            event["rev"] == rev
            and event["case"] == kind
            and len(event["results"]) == len(LANES)
        )
        price = 99000 if a else 98000
        high = kind not in (("back", "same") if a else ("front", "same"))
        prior = 102000 if high else 100000 if a else 99000
        old = event["old"]
        cur = event["now"]
        origin(old, prior - 4000, not (kind == "held" and a))
        origin(cur, price - 4000)
        start = event["start"]
        delay = 1650 if kind == "late" and a else 0
        sequence(
            last, old["at"], old["cart"]["at"], cur["at"], cur["cart"]["at"], start
        )
        need(delay <= event["sent"] - start < delay + 100)
        last = start + DUE + 300
        known = ordered["events"][rev - 1]["now"]["listing"]
        listing = cur["listing"]
        need(listing["offer"] == known["offer"] and listing["html"] == known["html"])
        pair = (listing["html"], listing["offer"])
        need(seen.setdefault(price, pair) == pair)
        edit = a and kind == "edit"
        stock = a and kind == "stock"
        withdrawn = kind == "withdraw" and a
        change = event["change"]
        if edit or stock:
            woo.validate_cart(change["cart"], 95000 if edit else 0, 4001 if edit else 0)
            sequence(start, change["at"], change["cart"]["at"])
        else:
            need(change is None)
        if withdrawn:
            sequence(start, event["revoked"])
        else:
            need(event["revoked"] is None)
        for lane, ((rule, fmt), r, log) in enumerate(
            zip(LANES, event["results"], logs, strict=True)
        ):
            h = r["host"]
            proof = "absent"
            if rule == "public":
                proof = prior
            if rule == "cart":
                proof = old["cart"]["total"] or None
            sequence(event["sent"], take(log, "send", rev), h["at"])
            check_document(h, log, known, rev, fmt, start + DUE, proof)
            status, inspect = decision(kind, a, rule, paid[lane], proof)
            paid[lane] |= inspect
            need(
                h["status"] == status
                and type(h["paid"]) is int
                and h["paid"] == int(paid[lane])
            )
            need(("quote" in r) == ("ask" in r) == inspect)
            need(all((k in h) == inspect for k in ("reserved", "quote", "received")))
            need(
                all(
                    (k in h) == (status == "sent")
                    for k in ("submit", "ttl", "notification")
                )
            )
            if status == "late":
                need(h["loaded"] + 1250 >= start + DUE)
            if inspect:
                need(h["loaded"] + 1250 < start + DUE)
                peek = r["ask"]
                quote = r["quote"]
                need(peek["rev"] == rev)
                q = quote["bill"]
                need(q["rev"] == rev)
                woo.validate_cart(
                    {k: v for k, v in q.items() if k != "rev"},
                    0 if stock else price - 4000,
                    0 if stock else 4000 + int(edit),
                )
                sequence(
                    h["loaded"],
                    h["reserved"],
                    peek["asked"],
                    take(log, "ask", rev),
                    quote["start"],
                    q["at"],
                    quote["end"],
                )
                if change:
                    sequence(
                        peek["asked"],
                        change["at"],
                        change["cart"]["at"],
                        quote["start"],
                    )
                if withdrawn:
                    sequence(peek["asked"], event["revoked"], quote["start"])
                ordered_q = {
                    k: q[k]
                    for k in (
                        "rev",
                        "sku",
                        "zone",
                        "currency",
                        "quantity",
                        "available",
                        "status",
                        "unit",
                        "shipping",
                        "total",
                        "at",
                    )
                }
                need(h["quote"] == sha(compact(ordered_q).encode()))
                sequence(
                    quote["end"],
                    take(log, "quote", rev, h["quote"]),
                    h["received"],
                    h["done"],
                )
            if status == "sent":
                sequence(h["received"], h["submit"], h["done"])
                need(
                    h["received"] + 1250 < start + DUE
                    and type(h["notification"]) is int
                    and h["notification"] > 0
                    and type(h["ttl"]) is int
                    and h["ttl"] >= 1000
                    and abs(start + DUE - 200 - h["submit"] - h["ttl"]) <= 5
                )
            frames = r["frames"]
            need(
                len(frames) == 148
                and all(abs(t - j * 20) < 100 for j, (t, _) in enumerate(frames))
            )
            need(all(0 < y[0] - x[0] <= 100 for x, y in pairwise(frames)))
            metric = pixels(frames, price)
            need(metric["wrong"] == metric["stale"] == metric["unknown"] == 0)
            sequence(h["done"], start + frames[-1][0])
            last = max(last, start + frames[-1][0])
            if status == "sent":
                need(metric["span"] >= 1000 and start + metric["first"] >= h["submit"])
            else:
                need(metric["first"] is None)
            series.append(
                {
                    "case": kind,
                    "rev": rev,
                    "lane": lane,
                    "rule": rule,
                    "format": fmt,
                    "status": status,
                    "asked": inspect,
                    "cost": h["bytes"],
                    "published": start,
                    "ms": metric,
                }
            )
    for log in logs:
        need(next(log, None) is None)
    return series


def sources():
    return {p: digest(ROOT / p) for p in SOURCES}


def verified():
    need(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    need(sources() == doc["sources"])
    woo.verified()
    audit(doc["first"], doc["repeat"])
    audit(doc["repeat"])
    return doc


def summary(runs):
    main = [x for x in runs if x["rev"] <= 8]
    return {
        "decisions": len(runs),
        "samples": len(runs) * 148,
        "checks": sum(x["asked"] for x in runs),
        "shown": sum(x["ms"]["first"] is not None for x in runs),
        "unknown": sum(x["ms"]["unknown"] for x in runs),
        "correct_window": dict(
            Counter(
                x["rule"]
                for x in main
                if x["ms"]["span"] >= 1000
                and (x["case"] == "front") == bool(x["rev"] % 2)
            )
        ),
    }


def main():
    result = verified()
    for k in ("first", "repeat"):
        print(k, summary(audit(result[k], result["repeat"])))
    if sys.argv[1:] == ["--replay"]:
        from .catch_renew_roundtrip_run import run

        print("new", summary(audit(run("measure"))))


if __name__ == "__main__":
    main()
