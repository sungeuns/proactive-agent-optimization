"""Reconcile actual TLS requests, consent and frame samples across the four readers."""

import json
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_bulletin_wide_source as extended
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_watchlist import continuous, pixels

OUT = ROOT / "results/catch-renew-bulletin.json"
RAW = OUT.parent / "measured"
PATH = "/wp-json/offerwatch/v1/"
CAT = PATH + "catalog"
ROUTES = {
    "plain": "/offers.html",
    "timed": "/preview.html",
    "current": "/current",
    "bulletin": PATH + "bulletin",
}
MAIN = ["one", "ten", "hundred", "full", "overflow"]
EXTRA = ["late", "fee", "cancel", "lower", "long"]
PINS = {
    "base": "5f4eb278715e6b9c21bf41447ae7bf20f255b63e92b9440252180f5ed00567e2",
    "base-edges": "fc3b0389a8fbc32c3c21eae68f271ce71e6e87415734eeec032532bd592f19c1",
    "wide": "19712da395aa2f4e0a80fc58d8e72675b52a649e6f423dc5f7b07cde1cafa8d1",
    "wide-edges": "3b1d31ef5f13a1cea900b7f7321bee0f0a372db2e2e8843ed02ea950c609cac8",
}


def need(ok):
    if not ok:
        raise ValueError("Bulletin replay mismatch")


def raw(key):
    data = (RAW / f"catch-renew-bulletin-{key}.json").read_bytes()
    need(sha256(data).hexdigest() == PINS[key])
    obj = json.loads(data)
    pixels(obj)
    need(obj["tls"] == {"version": "TLSv1.3", "mismatchRejected": True})
    return obj


def sources():
    paths = [
        "tools/offerwatch_renew_" + tag + ".py"
        for tag in ("watchlist", "watchlist_agent", "bulletin", "bulletin_cli")
    ]
    paths += [
        "optional/catch_renew_bulletin_" + tag
        for tag in (
            "live.py",
            "tls.py",
            "run.sh",
            "native_live.py",
            "wide_live.py",
            "wide_run.sh",
            "wide_source.py",
        )
    ]
    paths += [
        "optional/catch_renew_watchlist_native.php",
        "optional/catch_renew_cartlink_native_live.py",
        "optional/native_display.py",
        "research/catch-renew-bulletin-plan.ko.md",
        "research/catch-renew-bulletin-wide-plan.ko.md",
    ]
    hashes = {k: sha256(source(k)).hexdigest() for k in paths}
    hashes["v1Woo"] = extended.PIN
    hashes["v2Woo"] = sha256(extended.plugin()).hexdigest()
    old = source("tools/offerwatch_renew_bulletin.py").replace(
        b"require(len(rows) <= 1000)",
        b"require(len(rows) <= (300 if path == BULLETIN else 1000))",
    )
    hashes["v1Decoder"] = sha256(old).hexdigest()
    need(
        hashes["v1Decoder"]
        == "5d5f952e5e07702222ef04990b1a77b60236e00508ccfd5dc1c448867e32e07f"
    )
    return hashes


def response(requests, read):
    path, begin, received, at, nxt, more, n, _ = read
    pairs = [
        j
        for j in requests
        if j[0] == path
        and begin <= j[1] <= j[2] <= received
        and j[4:] == [at, nxt, more, n]
    ]
    need(
        len(pairs) == 1
        and begin // 1000 <= at <= received // 1000
        and received - begin <= 3000
    )
    requests.remove(pairs[0])
    return pairs[0][3]


def record(rec, wide):
    key = rec["case"]
    count = rec["count"]
    start, end = rec["start"], rec["end"]
    t = start * 1000
    need(count == dict(zip(MAIN, [1, 10, 100, 300, 301])).get(key, 1))
    need(end == start + (9 if key == "long" else 4))
    frames = rec["frames"]
    need(frames[0][0] < t and frames[-1][0] > end * 1000)
    need(all(0 < q[0] - p[0] < 200 for p, q in pairwise(frames)))
    registration = rec["enrollment"].copy()
    requests = rec["requests"].copy()
    result = {}
    for i, (lane, path) in enumerate(ROUTES.items(), 1):
        add = rec["add"][lane]
        (saved,) = add["reads"]
        initial = saved[-1]
        need(initial[1:] == ["CL-301", 120000, 120000, 5000, True, None, None, None])
        need(saved[0] == CAT and saved[4:7] == [None, False, 301])
        need(add["events"][0][1] == {"status": "added", "count": 1, "as_of": saved[3]})
        fee = response(registration, saved)
        reads = rec["lanes"][lane]["reads"]
        events = rec["lanes"][lane]["events"]
        need(len(events) == 2 and len(reads) in (2, 3))
        size = sum(response(requests, r) for r in reads)
        first, latest = reads[0], reads[-1]
        need(
            first[0] == path == reads[1][0]
            and t - 3000 <= first[1] < t - 2600
            and first[2] < t
        )
        need(add["events"][0][0] < first[1] and first[2] <= events[0][0] < reads[1][1])
        if key in ("late", "fee", "cancel", "lower"):
            need(first[2] < rec["change"] < t)
        dated = lane in ("timed", "bulletin") and key != "late"
        html = lane in ("plain", "timed")
        need(
            first[4:]
            == [
                start if dated else None,
                False,
                301 if html else 0,
                initial if html else None,
            ]
        )
        need(events[0][1]["status"] == "waiting")
        due = events[0][1]["next"] * 1000
        need(
            abs(due - (t + 350 if dated else first[1] + 9000)) < 5
            and abs(reads[1][1] - due) < 250
        )
        in_time = dated or key == "long"
        active = in_time and key != "cancel"
        overflow = lane == "bulletin" and not wide and count == 301
        need(len(reads) == 2 + int(overflow))
        if overflow:
            need(
                reads[1][5:] == [True, 300, None]
                and latest[0] == CAT
                and reads[1][2] <= latest[1]
            )
        need(latest[5] is False)
        need(latest[6] == (301 if html else count if active else 0))
        need((start <= latest[3] < end) == in_time)
        expected = 94000 if key == "lower" else 95000
        if active:
            need(
                latest[-1]
                == initial[:3]
                + [expected, 5001 if key == "fee" else 5000, True, expected, start, end]
            )
        elif html:
            need(latest[-1][3] == 120000 and latest[-1][6:] == [None] * 3)
        else:
            need(latest[-1] is None)
        accepted, event = events[1]
        need(accepted >= latest[2] and event["reads"] == len(reads) - 1)
        submitted = event["status"] == "submitted"
        if submitted:
            need(
                active
                and key != "fee"
                and event["sku"] == "CL-301"
                and event["total_krw"] == expected + 5000
                and event["until"] == end
            )
        else:
            need(event["status"] in ("waiting", "late", "unconfirmed"))
        label = "lower" if key == "lower" else "exact"
        span, after = continuous(frames, i, label, t, end * 1000)
        if span:
            need(submitted and span[0] >= latest[2])
        result[lane] = {
            "reads": len(reads),
            "bytes": size,
            "registration": fee,
            "sent": submitted,
            "visible": [v - t for v in span],
            "label": label if span else "blank",
            "timely": bool(span and span[1] - span[0] >= 300),
            "lateFrames": after,
            "unknown": sum(f[i] == "unknown" for f in frames),
        }
    need(not registration and not requests)
    return result


def derive():
    result = {"pins": PINS, "sources": sources()}
    for trial in ("base", "wide"):
        cases = {}
        for k, names in [(trial, MAIN), (trial + "-edges", EXTRA)]:
            obj = raw(k)
            need(obj["pixels"] == raw("base")["pixels"])
            need([r["case"] for r in obj["records"]] == names)
            for rec in obj["records"]:
                cases[rec["case"]] = record(rec, trial == "wide")
        stats = {
            k: {
                field: sum(cases[case][k][field] for case in MAIN)
                for field in ("reads", "bytes", "registration", "timely")
            }
            for k in ROUTES
        }
        result[trial] = {"cases": cases, "main": stats}
    return result


def check():
    x = derive()
    need(x == json.loads(OUT.read_bytes()))
    return x


if __name__ == "__main__":
    print(check()["wide"]["main"])
