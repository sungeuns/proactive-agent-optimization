"""Verify same-price recurrence from the shop clock, PriceBuddy receipts and browser samples."""

import hashlib
import json

from . import lantern_bridge_repeat as repeat
from . import lantern_bridge_run as experiment
from .woo.runtime import ROOT

FILE = ROOT / "results/measured/lantern-bridge.json"
PIN = "c4fb97cc94f51c14eb33852f6044d84d871262f907bec3627cbd4e70caf746d3"
REPEAT = ROOT / "results/measured/lantern-bridge-repeat.json"
REPEAT_PIN = "b58d2842546e8787e950954afd8b8f512868bc198a0803f7489e05ccbbfb8f68"
POLICIES = ("cache", "open", "twice", "timer", "edges")
KEYS = tuple(fmt + "_" + name for name in POLICIES for fmt in ("html", "json"))
DELAYS = (0, 600, 1200, 2100, 600, 2100, 0, 1200, 2100, 1200, 600, 0)
TITLE = "Price drop: Tea (₩9,000)"


def need(ok):
    if not ok:
        raise ValueError("Unexpected PriceBuddy observation")


def encode(obj):
    return (
        json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()


def exact(left, right):
    need(encode(left) == encode(right))


def stamp(t):
    need(type(t) is int and t > 0)
    return t


def keys(record, names):
    need(type(record) is dict and set(record) == set(names.split()))


def load(again=False):
    raw = (REPEAT if again else FILE).read_bytes()
    need(hashlib.sha256(raw).hexdigest() == (REPEAT_PIN if again else PIN))
    doc = json.loads(raw)
    need(raw == encode(doc))
    return doc


def duration(screen, key, sent, end):
    keys(screen, "key title at end samples")
    exact([screen[k] for k in ("key", "title", "at", "end")], [key, TITLE, sent, end])
    last = sent
    start = None
    longest = 0
    for moment, visible in screen["samples"]:
        need(last <= stamp(moment) < min(sent + 950, end) and type(visible) is bool)
        if not visible:
            start = None
        elif start is None or moment - last > 100:
            start = moment
        else:
            longest = max(longest, moment - start)
        last = moment
    return longest


def timeline(i, epoch):
    base = epoch + i * 6000
    start = base + DELAYS[i]
    end = start + 3000
    times = {
        "cache": [start + 100, end + 100],
        "open": [start + 100],
        "twice": [start + 100, start + 1500],
        "timer": [base + 1000, base + 4000],
        "edges": [start + 100, end + 100],
    }
    offset = (3 * i) % 10
    order = KEYS[offset:] + KEYS[:offset]
    return (
        start,
        end,
        sorted(
            [(key, due) for key in order for due in times[key.split("_")[1]]],
            key=lambda pair: pair[1],
        ),
    )


def check(doc):
    keys(doc, "writer sources upstream lock shop browser initial rounds epoch screen")
    need(doc["writer"] in ("bridge", "bridge-repeat"))
    again = doc["writer"] == "bridge-repeat"
    exact(doc["sources"], repeat.sources() if again else experiment.sources())
    exact(
        doc["upstream"],
        "1e6d56139b8ecd54895ed68655ad987a02c81980011b95ccd695b8ee9f5de1f3",
    )
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(
        doc["shop"], {"php": "8.5.4", "laravel": "13.47.0", "cache": 720, "arms": KEYS}
    )
    need(
        len(doc["browser"].split(".")) == 4
        and all(k.isdigit() for k in doc["browser"].split("."))
    )
    epoch = stamp(doc["epoch"])
    keys(doc["screen"], "errors rows")
    exact(doc["screen"]["errors"], 0)
    screens = iter(doc["screen"]["rows"])
    counts = {k: 0 for k in KEYS}
    previous = {k: None for k in KEYS}
    normal = {}
    results = {k: [] for k in KEYS}
    last = 0

    def step(entry, key, due, start, end, report):
        nonlocal last
        registration = due is None
        name = key.split("_")[1]
        t = stamp(entry["start"])
        finish = stamp(entry["finish"])
        need(last <= t <= finish)
        if registration:
            need(finish <= epoch)
        else:
            exact(entry["due"], due)
            need(t >= due - 1)
        last = finish
        if registration or name != "cache":
            ((instant, amount),) = entry["requests"]
            need(t <= stamp(instant) <= finish)
            price = 9000 if start <= instant < end else 10000
            exact(amount, price)
            report["origin"] += 1
        else:
            exact(entry["requests"], [])
            price = 10000
        need(t // 1000 <= stamp(entry["last"]) <= finish // 1000)
        # Price.created_at was not observed directly in this trial. Bracket
        # the creation second between last_checked and the response time.
        span = (entry["last"], finish // 1000)
        if price == 10000:
            normal[key] = span
        message = entry["notified"]
        need(type(message) is bool)
        if price == 10000 or previous[key] is None:
            need(message == (price == 9000))
        elif message:
            need(normal[key][1] >= previous[key][0])
        else:
            need(normal[key][0] < previous[key][1])
        if message:
            previous[key] = span
        counts[key] += int(message)
        keys(
            entry,
            "key start finish requests price last current notified total title"
            + ("" if registration else " due")
            + (" sent" if message else ""),
        )
        exact(
            [
                entry[k]
                for k in ("key", "price", "current", "notified", "total", "title")
            ],
            [key, price, price, message, counts[key], TITLE if message else None],
        )
        if message:
            sent = stamp(entry["sent"])
            need(finish <= sent)
            last = sent
            visible = duration(next(screens), key, sent, end)
            report.update(
                db=report["db"] + 1,
                visible_ms=max(visible, report["visible_ms"]),
                success=int(max(visible, report["visible_ms"]) >= 500),
                duplicate=int(report["db"] > 0),
                delay=sent - start,
            )
        report["attempts"] += 1

    for key, entry in zip(KEYS, doc["initial"], strict=True):
        step(entry, key, None, 0, 0, {"attempts": 0, "origin": 0})
    need(epoch - last >= 2500 if again else 300 <= epoch - last < 2500)
    for i, rows in zip(range(12), doc["rounds"], strict=True):
        for key in KEYS:
            results[key].append(
                {
                    "origin": 0,
                    "attempts": 0,
                    "db": 0,
                    "duplicate": 0,
                    "visible_ms": 0,
                    "success": 0,
                    "delay": None,
                }
            )
        start, end, schedule = timeline(i, epoch)
        for entry, (key, due) in zip(rows, schedule, strict=True):
            step(entry, key, due, start, end, results[key][-1])
    need(next(screens, None) is None)
    return results


def summary(scores):
    return {
        key: {
            field: sum(x[field] for x in rows)
            for field in ("attempts", "origin", "db", "success", "duplicate")
        }
        for key, rows in scores.items()
    }


if __name__ == "__main__":
    for again in (False, True):
        for k, row in summary(check(load(again))).items():
            print("repeat" if again else "first", k, row)
