"""Rebuild the cart truth, subscriber inbox and visible-time scores after restart."""

import gzip
import json
import sys
from statistics import median

from tools import offerwatch_renew_lotkeep as keep

from . import catch_renew_lotbell as baseline
from . import catch_renew_lotkeep_capture as lab
from .catch_renew_cartbell_score import score, spans
from .catch_renew_readycast import exact, need, old, stamps

OUT = baseline.OUT.with_name("catch-renew-lotkeep.json")
PINS = {
    "first": "5f7328d842049c452050f7b23a34abcc717e4464b97f836c7a8ef897569a7c66",
    "repeat": "93f42b0e1334d6593d173ccc874f7c947834dfb50197ea16b5adb29ae3b15a88",
}
LANES = ("html", "saved", "sequence", "marker")
QTY = (2, 1)


def load(mode):
    buf = lab.path(mode).read_bytes()
    exact(old.lab.digest(buf), PINS[mode])
    raw = gzip.decompress(buf)
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["mode"], mode)
    return doc


def basket(record):
    return record[3][QTY] and record[0]["unit"] == 96000


def evidence(rows, items):
    seller = keep.create(lab.MARKET)
    reader = keep.create(lab.MARKET, lab.kit.CONFIG)
    seq = 0
    last = [0] * 4
    prev = None
    for i, (row, (req, r, _caps, actual)) in enumerate(zip(rows, items, strict=True)):
        stamp = r["after"] // 1000
        stamps(row["received"], row["committed"])
        packet = keep.publish(seller, {"local": r["seller"], "observed": stamp})
        exact(packet, row["seller"])
        current = packet["current"]
        menu = current["menu"]
        seq += menu != prev
        prev = menu
        if req["rule"] != "other":
            exact("21" in menu["allowed"], actual[QTY])
            for t, code in enumerate(keep.PAIRS):
                if code not in menu["allowed"]:
                    last[t] = seq
        exact([packet["lastShort"], current["seq"]], [last, seq])
        if i == 1:
            need(not {"reading", "got", "reconnect", "wire", "bytes"} & row.keys())
            continue
        stamps(row["committed"], row["reconnect"], row["got"], row["returned"])
        if i == 2:
            stamps(r["after"] + row["step"][1] * 1000, row["reconnect"])
        exact(row["wire"], packet)
        need(0 < len(keep.encode(packet)) < row["bytes"])
        for key, at in (
            [("reading", "got"), ("again", "againAt")]
            if i == 2
            else [("reading", "got")]
        ):
            expected = keep.accept(
                reader, {"packet": packet, "now": row[at] // 1000, "cancel": []}
            )
            exact(row[key], expected)
        if i == 2:
            stamps(row["returned"], row["againAt"], row["againDone"])
            exact(row["again"]["changed"], [])
            exact(row["again"]["inbox"], row["reading"]["inbox"])
        else:
            exact(row["reading"]["inbox"], {})
    first, _, back, end = rows
    stamps(first["returned"], rows[1]["ask"])
    stamps(rows[1]["committed"], back["ask"])
    stamps(back["againDone"], end["ask"])
    a, b, c, d = map(basket, items)
    need(not d)
    # The public form, the baseline and the extra evidence are scored against
    # actual complete carts, including the hidden rule and the temporary high.
    public = [
        item[0]["unit"] == 96000 and baseline.common.fits(QTY, item[2]["html"])
        for item in items
    ]
    saved = not a and c
    missed = items[1][0]["rule"] != "other" and not items[1][3][QTY]
    expected = [
        not public[0] and public[2],
        saved,
        saved or (c and back["wire"]["current"]["seq"] >= 3),
        saved or (c and missed),
    ]
    exact(back["decisions"], expected)
    exact(back["reading"]["changed"], ["one"] if expected[-1] else [])
    exact(end["reading"]["withdrawn"], ["one"] if expected[-1] else [])
    return c and not (a and b), expected


def verify(doc):
    records = baseline.shop(doc, lab)
    screen = doc["trial"]["stream"]
    frames = screen["frames"]
    exact(len(doc["templates"]), 4)
    for m in doc["templates"]:
        exact(sorted(m.values()), ["blank", "exact", "wrong"])
    unknown = 0
    previous = screen["start"]
    for frame in frames:
        exact(len(frame), 4)
        for t, u, state in frame:
            stamps(previous, t, u, screen["end"])
            previous = u
            need(state in ("exact", "unknown", "blank"))
            unknown += state == "unknown"
    for edge in (frames[0], frames[-1]):
        exact([x[-1] for x in edge], ["blank"] * 4)
    views = list(zip(*frames, strict=True))
    events = iter(screen["events"])
    cases = []
    order = range(4) if doc["mode"] == "first" else range(3, -1, -1)
    for j in range(0, len(records), 4):
        rows = doc["rows"][j : j + 4]
        truth, decisions = evidence(rows, records[j : j + 4])
        first, _, back, close = rows
        cause, delay, _ = back["step"]
        start = back["store"]["after"]
        stop = close["store"]["before"]
        end = close["store"]["after"]
        until = doc["rows"][j + 4]["ask"] if j + 4 < len(records) else screen["end"]
        stamps(start, back["returned"], stop, end, close["returned"], until)
        stamps_by_lane = {}
        for phase in (0, 1):
            for k in order:
                if not decisions[k]:
                    continue
                label, value, index, sent, begin, done, ref = next(events)
                exact(index, j + 2)
                need(ref > 0)
                if phase == 0:
                    exact([label, value], [k + 1, 292000])
                    stamps(back["returned"], sent, back["againAt"])
                    stamps(sent, begin, done, stop)
                    stamps_by_lane[k] = (ref, begin)
                else:
                    exact([label, value, ref], ["close", k + 1, stamps_by_lane[k][0]])
                    stamps(close["returned"], sent, begin, done, until)
        lanes = []
        for i, view in enumerate(views):
            part = [p for p in view if first["ask"] <= p[0] and p[1] < until]
            exacts = [p for p in part if p[2] == "exact"]
            exact(bool(exacts), decisions[i])
            if exacts:
                stamps(stamps_by_lane[i][1], exacts[0][1])
                need(any(p[2] == "blank" and p[0] > exacts[-1][1] for p in part))
            _, early = spans(part, first["ask"], start)
            need(not early)
            result = score(part, start, stop, end, until)
            lanes.append(
                {
                    "notice": bool(exacts),
                    "visibleMs": result["valid"],
                    "firstMs": result["first"],
                    "lateMs": result["stale"],
                }
            )
        cases.append(
            {
                "mode": doc["mode"],
                "scene": cause,
                "delay": delay,
                "eligible": truth,
                "windowUs": stop - start,
                "readyUs": back["returned"] - start,
                "mcpUs": back["got"] - back["reconnect"],
                "lanes": lanes,
            }
        )
    need(next(events, None) is None)
    return cases, {
        "samples": 4 * len(frames),
        "unknown": unknown,
        "carts": len(records),
        "notices": len(screen["events"]) // 2,
        "repeatReads": len(cases),
    }


def group(rows):
    eligible = sum(r["eligible"] for r in rows)
    outcomes = {}
    for i, lane in enumerate(LANES):
        positive = [r["lanes"][i] for r in rows if r["eligible"]]
        negative = [r["lanes"][i] for r in rows if not r["eligible"]]
        outcomes[lane] = {
            "timely": {
                str(t): sum(x["visibleMs"] >= t for x in positive)
                for t in (250, 500, 750)
            },
            "detected": sum(x["notice"] for x in positive),
            "false": sum(x["notice"] for x in negative),
            "residualMs": sum(x["lateMs"] for x in positive),
            "falseMs": sum(x["visibleMs"] for x in negative),
        }
    return {
        "total": len(rows),
        "eligible": eligible,
        "lanes": outcomes,
        "medianReadyUs": median(x["readyUs"] for x in rows),
        "medianMcpUs": median(x["mcpUs"] for x in rows),
    }


def report():
    first, a = verify(load("first"))
    repeat, b = verify(load("repeat"))
    exact(
        [(r["scene"], r["delay"], r["eligible"]) for r in first],
        [(r["scene"], r["delay"], r["eligible"]) for r in repeat[::-1]],
    )
    cases = first + repeat
    return {
        "first": a,
        "repeat": b,
        "screens": group(cases),
        "cases": cases,
        "delays": {
            str(d): group([r for r in cases if r["delay"] == d]) for d in lab.WAITS
        },
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(raw == OUT.read_bytes())
    for k in ("first", "repeat", "screens", "delays"):
        print(k, data[k])
