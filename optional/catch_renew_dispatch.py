"""Verify screen-level deadlines, transcripts and guest price checks on shared display slots."""

import base64
import hashlib
import json
import sys
import zlib
from collections import Counter
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from . import catch_renew_dispatch_live as lab

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-dispatch.json"
PIN = "c745ef75716c10fc4e4b0cf48abf05b05f7c1ebc52555ef32b958215aca17396"
SOURCES = (
    ["research/catch-renew-dispatch" + s + ".ko.md" for s in ("-plan", "-order-plan")]
    + [
        "optional/catch_renew_dispatch" + s
        for s in (".php", ".cjs", "_run.py", "_live.py")
    ]
    + [
        "tools/offerwatch_renew_dispatch.js",
        "optional/catch_renew_roundtrip_live.py",
        "optional/catch_renew_shelfstart_woo_live.py",
        "optional/catch_renew_shelfstart_woo.php",
        "optional/woo/bootstrap.php",
        "optional/woo/patch.php",
        "optional/woo/runtime.py",
        "optional/native_display.py",
        "optional/catch_finish_host.py",
    ]
)
SKUS = lab.SKUS
compact = lab.compact


def sha(b):
    return hashlib.sha256(b).hexdigest()


def need(ok):
    if not ok:
        raise ValueError("Inconsistent display evidence")


def stamps(*times):
    need(
        all(type(x) is int and x > 0 for x in times)
        and all(x <= y for x, y in pairwise(times))
    )


def sources():
    return {name: sha((ROOT / name).read_bytes()) for name in SOURCES}


def acquire(mode):
    from .catch_renew_dispatch_run import run

    before = sources()
    d = run(mode)
    need(before == sources())
    return {"mode": mode, "sources": before, "data": d}


def pixels(frames, sku, until):
    start = last = first = None
    span = late = 0
    for t, k in frames:
        if k != sku:
            start = None
            continue
        first = t if first is None else first
        if start is None or t - last > 100:
            start = t
        last = t
        if t >= until:
            late += 1
        else:
            span = max(span, t - start)
    return {
        "first": first,
        "last": last,
        "span": span,
        "stale": late,
        "match": span >= 1000 and not late,
    }


def take(log, *event):
    r = next(log, None)
    need(r and r[1:] == list(event))
    return r[0]


def check_rendering(d):
    labels = {"blank", *SKUS, *(sku + "+" for sku in SKUS)}
    need(set(d["images"]) == labels)
    raw = {
        k: zlib.decompress(base64.b64decode(v, validate=True))
        for k, v in d["images"].items()
    }
    need(
        all(len(x) == 620 * 170 * 4 for x in raw.values())
        and len(set(raw.values())) == len(labels)
    )
    need(
        not any(raw["blank"]) and {sha(v): k for k, v in raw.items()} == d["templates"]
    )


def proof(h, log, lane, case, rev, catalog, keys):
    need(type(h["rev"]) is int and type(h["bytes"]) is int)
    if h["status"] not in ("sent", "late"):
        need(not ({"notification", "ttl", "submit"} & set(h)))
    expected = lab.page(lane, case, rev, catalog, keys)
    data = expected["raw"].encode()
    meta = compact(expected["meta"]).encode()
    need(h["rev"] == rev and h["listing"] == sha(data) and h["meta"] == sha(meta))
    need(h["bytes"] == len(data) + len(meta))
    stamps(
        h["at"], take(log, "read", rev, h["listing"], h["meta"]), h["loaded"], h["done"]
    )


def check_prices(slate, case):
    t = slate["base"] * 1000
    stamps(slate["state"]["at"], slate["ready"], t)
    need(slate["state"]["counts"] == [2, 2, int(case == "reserved")])
    ends = dict(zip(SKUS, lab.CASES[case.removeprefix("slow")], strict=True))
    need(set(slate["catalog"]) == set(SKUS))
    for sku, r in slate["catalog"].items():
        need(r["until"] == t + 1000 * ends[sku])
        need(r["offer"]["sku"] == sku and len(r["offer"]["offers"]) == 1)
        q = r["offer"]["offers"][0]
        need(
            int(datetime.fromisoformat(q["validThrough"]).timestamp()) * 1000
            == r["until"]
        )
        need(q["priceCurrency"] == "KRW" and q["price"] == str(lab.PRICES[sku]))
        need(q["availability"] == "https://schema.org/InStock")
        need(
            "Demo " + sku[-1] + "</h1>" in r["html"]
            and f"Current price is: &#8361;{lab.PRICES[sku]:,}." in r["html"]
        )
        need("<time" not in r["html"])
    return t


def checkout(r, h, log, ticket, case, until):
    rev = ticket["rev"]
    sku = ticket["sku"]
    need(("revoked" in r) == (case == "withdraw"))
    need(type(r["ask"]["rev"]) is int and type(h["ticket"]["rev"]) is int)
    need(
        h.get("ticket") == ticket and r["ask"]["sku"] == sku and r["ask"]["rev"] == rev
    )
    q = r["quote"]
    b = q["bill"]
    need(all(type(b[k]) is int for k in ("rev", "status", "quantity", "until")))
    need(b["rev"] == rev and b["sku"] == sku and b["series"] == case)
    need(
        b["zone"] == "63122"
        and b["quantity"] == 1
        and b["currency"] == "KRW"
        and b["until"] == until
    )
    need(h["quote"] == sha(compact(b).encode()))
    stamps(
        ticket["asked"],
        r["ask"]["asked"],
        take(log, "ask", rev),
        q["begin"],
        b["started"],
        b["finished"],
        q["end"],
        take(log, "quote", rev, h["quote"]),
        h["received"],
        h["done"],
    )
    if case.startswith("slow"):
        need(q["end"] - b["finished"] >= 699)
    if case == "reserved" and sku == "OW-C":
        need(b["status"] == 400 and "total" not in b)
        return "reject"
    fee = int(case == "fee" and sku == "OW-A")
    need(b["status"] == 201 and b["shipping"] == 4000 and b["fee"] == fee)
    need(b["total"] == b["unit"] + 4000 + fee)
    # Woo may already be charging the regular price when queried past expiry.
    if b["unit"] == 120000:
        need(b["started"] >= until and case != "withdraw" and "revoked" not in r)
        return "reject"
    need(b["unit"] == lab.PRICES[sku])
    if case == "withdraw":
        stamps(r["ask"]["asked"], r["revoked"], q["begin"])
        return "off"
    need("revoked" not in r)
    if fee:
        return "reject"
    need(("submit" in h) == ("ttl" in h))
    if "submit" in h:
        stamps(h["received"], h["submit"], h["done"])
        need(
            h["received"] + 1400 < until and type(h["ttl"]) is int and h["ttl"] == 1170
        )
    if h.get("submit", h["received"]) + 1400 >= until:
        return "late"
    return "sent"


def audit(doc):
    d = doc["data"]
    pace = doc["mode"] == "pace"
    if pace:
        from .catch_renew_dispatch_pace import runner, signatures

        need(doc["sources"] == signatures())
        lanes = runner.LANES
        cases = runner.ORDER
    else:
        need(doc["sources"] == sources() and doc["mode"] in ("measure", "repeat"))
        lanes = lab.LANES
        cases = list(lab.CASES)
    need(d["shop"]["woocommerce"] == "11.4.1" and d["shop"]["wordpress"] == "7.2")
    need(
        d["environment"]["openclaw"] == "2026.12.12"
        and d["lanes"] == list(map(list, lanes))
    )
    check_rendering(d)
    reverse = doc["mode"] == "repeat"
    if reverse:
        cases = list(reversed(cases[:6])) + ["slow357", "slow735", "slow753"]
    need(cases == [x["case"] for x in d["events"]])
    last = 0
    tasks = []
    ids = set()
    history = [[] for _ in lanes]
    for lane, trace in zip(lanes, d["logs"], strict=True):
        log = iter(trace["activity"])
        started, op, pid = next(log)
        need(op == "start" and pid not in ids)
        ids.add(pid)
        h = trace["initial"]
        need(h["status"] == "enrolled")
        stamps(started, h["at"])
        proof(h, log, lane, "start", 0, {}, [])
        last = max(last, h["done"])
        tasks.append(log)
    result = []
    for step, e in enumerate(d["events"]):
        case = e["case"]
        slate = e["slate"]
        catalog = slate["catalog"]
        t = check_prices(slate, case)
        stamps(last, slate["state"]["at"])
        last = t + lab.DURATION
        need(len(e["frames"]) == len(tasks) and len(e["slots"]) == 3)
        for i, (log, lane, frames) in enumerate(
            zip(tasks, lanes, e["frames"], strict=True)
        ):
            fmt, exact = lane
            tried = set()
            displayed = {}
            need(
                len(frames) == 369
                and all(0 < b[0] - a[0] <= 100 for a, b in pairwise(frames))
            )
            for j, (ts, label) in enumerate(frames):
                need(type(ts) is int and 0 <= ts and abs(ts - j * 20) < 100)
                if pace and label == "unknown":
                    # Retain isolated render transitions. The gap earns no time.
                    need(
                        0 < j < len(frames) - 1
                        and frames[j - 1][1] == "blank"
                        and frames[j + 1][1] in SKUS
                    )
                else:
                    need(label == "blank" or label in SKUS)
            for j, slot in enumerate(e["slots"]):
                r = slot["results"][i]
                rev = 1 + step * 3 + j
                need(type(slot["rev"]) is int)
                keys = list(SKUS[:1] if case in ("join", "miss") and j == 0 else SKUS)
                if reverse and not case.startswith("slow"):
                    keys.sort(key=lambda k: catalog[k]["until"])
                need(
                    slot["keys"] == keys
                    and slot["rev"] == rev
                    and len(slot["results"]) == 4
                )
                start = t + 1000 + 2000 * j
                h = r["host"]
                need(0 <= slot["sent"] - start < 100)
                stamps(
                    slot["sent"],
                    take(log, "send", rev),
                    h["at"],
                    h["done"],
                    start + 2000,
                )
                proof(h, log, lane, case, rev, catalog, keys)
                options = [k for k in keys if k not in tried]
                if exact:
                    options = sorted(
                        (
                            k
                            for k in options
                            if catalog[k]["until"] > h["loaded"] + 1400
                        ),
                        key=lambda k: catalog[k]["until"],
                    )
                if pace:
                    recent = sorted(history[i][-3:])
                    estimate = recent[len(recent) // 2] if recent and i % 2 else 0
                    need(type(h["guard"]) is int and h["guard"] == estimate)
                    longer = [
                        k
                        for k in options
                        if catalog[k]["until"] > h["loaded"] + 1400 + estimate
                    ]
                    if longer:
                        options = longer
                if case == "withdraw" and j > 0:
                    options = []
                sku = options[0] if options else None
                due = None
                if sku:
                    tried.add(sku)
                    due = catalog[sku]["until"]
                    ticket = {
                        "series": case,
                        "rev": rev,
                        "sku": sku,
                        "unit": lab.PRICES[sku],
                        "shipping": 4000,
                        "due": due if exact else None,
                        "asked": h["loaded"],
                    }
                    status = checkout(r, h, log, ticket, case, due)
                    history[i].append(h["received"] - h["loaded"])
                else:
                    need(
                        set(r) == {"host"}
                        and not set(h) & {"ticket", "quote", "received"}
                    )
                    status = "off" if case == "withdraw" else "empty"
                need(h["status"] == status)
                metric = None
                if status == "sent":
                    stamps(h["received"], h["submit"], h["done"])
                    need(
                        type(h["notification"]) is int
                        and h["notification"] > 0
                        and h["ttl"] == 1170
                        and h["submit"] + 1400 < due
                    )
                    metric = pixels(frames, sku, due - t)
                    need(
                        metric["match"]
                        and metric["first"] + t >= h["submit"]
                        and metric["last"] + t <= h["submit"] + h["ttl"] + 150
                        and metric["last"] + t < due
                    )
                    displayed[sku] = metric
                else:
                    need("notification" not in h)
                result.append(
                    {
                        "case": case,
                        "step": j,
                        "lane": i,
                        "rev": rev,
                        "format": fmt,
                        "exact": exact,
                        "sku": sku,
                        "status": status,
                        "screen": metric,
                        "bytes": h["bytes"],
                        "wait": h.get("received", 0) - slot["sent"] if sku else None,
                    }
                )
            need(
                {label for ts, label in frames if label != "unknown"}
                == {"blank", *displayed}
            )
    for log in tasks:
        need(next(log, None) is None)
    return result


def summary(rows):
    return {
        "decisions": len(rows),
        "statuses": dict(Counter(x["status"] for x in rows)),
        "cases": {
            case: [
                sum(
                    x["screen"] is not None
                    for x in rows
                    if x["case"] == case and x["lane"] == i
                )
                for i in range(4)
            ]
            for case in dict.fromkeys(x["case"] for x in rows)
        },
    }


def verified():
    need(sha(OUT.read_bytes()) == PIN)
    docs = json.loads(OUT.read_bytes())
    need([d["mode"] for d in docs] == ["measure", "repeat"])
    for doc in docs:
        audit(doc)
    return docs


def main():
    for d in verified():
        print(d["mode"], summary(audit(d)))
    if sys.argv[1:] == ["--replay"]:
        for mode in ("measure", "repeat"):
            print(mode, summary(audit(acquire(mode))))


if __name__ == "__main__":
    main()
