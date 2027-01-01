"""Paired offline returns. Isolate the observed history from its representation."""

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree

from tools.sale_times import unique

from . import catch_finish_history as previous
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-finish-return.json"
PLAN = ROOT / "research/catch-finish-return-plan.ko.md"
PLAN_SHA = "be5273c65050cfe13923a47fd155662fdf1fed3b2295660c2d8ed1bab327563f"
PIN = "804fd21737ad48327a18308369e11e41088e96055804fc1371f3ad4d48ec5ddd"
SLOTS = (2, 3, 7)
CAPS = (100, 95)
SUBSET = 32
AGE = 10800
REASONS = ("live", "above", "missing", "aged", "future", "unobserved")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    prior = previous.sources()
    return {
        "plan": PLAN_SHA,
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "reader": digest(Path(previous.__file__).read_bytes()),
        "hourly_reader": prior["previous_reader"],
        "archive": prior["archive"],
        "credit": prior["credit"]
        | {
            "changes": "First observed episodes at fixed offline returns, 963 products. First 32 products of this slice rendered in paired HTML and JSON. Aggregate simulation only."
        },
        "window": prior["window"],
        "age_seconds": AGE,
    }


def labels(prices, cap):
    first = 0
    origins = [0] * len(prices)
    for i in range(1, len(prices)):
        if 0 < prices[i] <= cap:
            if prices[i - 1] > cap:
                origins[i] = i
                first = first or i
            else:
                origins[i] = origins[i - 1]
    return first, origins


def outcome(prices, times, cap, start, r):
    if r >= len(prices):
        return "unobserved"
    if start > r:
        return "future"
    for p in prices[start : r + 1]:
        if not p:
            return "missing"
        if p > cap:
            return "above"
    return "aged" if times[r] - times[start - 1] > AGE else "live"


def render(points):
    """Visible, well-formed HTML table and explicit structured snapshot JSON."""
    rows = "".join(f"<tr><td>{t}</td><td>{p or ''}</td></tr>" for t, p in points)
    html = (
        "<table><tr><th>UTC seconds</th><th>Delivered USD cents</th></tr>"
        + rows
        + "</table>"
    ).encode()
    structured = json.dumps(
        {
            "currency": "USD",
            "observations": [{"at": t, "total_cents": p or None} for t, p in points],
        },
        separators=(",", ":"),
    ).encode()
    return html, structured


def parse(html, structured):
    table = ElementTree.fromstring(html)
    a = [(int(row[0].text), int(row[1].text or 0)) for row in table.findall("tr")[1:]]
    doc = json.loads(structured, object_pairs_hook=unique)
    need(doc["currency"] == "USD")
    b = [(item["at"], item["total_cents"] or 0) for item in doc["observations"]]
    return a, b


def live(points, cap):
    # Independent scan through the full visible prefix.
    active = False
    for i in range(1, len(points)):
        prior = points[i - 1][1]
        if prior > cap and 0 < points[i][1] <= cap:
            active = points[-1][0] - points[i - 1][0] <= AGE and all(
                0 < p <= cap for _, p in points[i:]
            )
            break
    return active


def formats(row, points, caps, expected):
    row["pairs"] += 1
    for name, observations in (("current", points[-1:]), ("history", points)):
        bodies = render(observations)
        parsed = parse(*bodies)
        need(parsed[0] == parsed[1] == observations)
        for encoding, body, values in zip(
            ("html", "json"), bodies, parsed, strict=True
        ):
            counters = row[name][encoding]
            counters["bytes"] += len(body)
            for key, cap in caps.items():
                result = live(values, cap)
                need(result == (name == "history" and expected[key]))
                counters[key] += result


def new_row():
    return dict.fromkeys(
        (
            *REASONS,
            "amount_only_false",
            "amount_only_later",
            "amount_only",
            "pair_first",
            "pair_later",
            "pair_false",
            "pair_wrong_high",
            "strict_by_end",
            "history_by_end",
            "pair_by_end",
        ),
        0,
    )


def empty():
    return {
        "registrations": 0,
        "returns": {str(r): 0 for r in SLOTS},
        "caps": {
            str(c): {"eligible": 0, "schedules": {str(r): new_row() for r in SLOTS}}
            for c in CAPS
        },
        "parsed": {
            str(r): {
                "pairs": 0,
                **{
                    mode: {
                        fmt: {"bytes": 0, "95": 0, "100": 0} for fmt in ("html", "json")
                    }
                    for mode in ("current", "history")
                },
            }
            for r in SLOTS
        },
    }


def score(data, times, prices, decode=False):
    data["registrations"] += 1
    n = len(prices)
    caps = {"100": prices[0], "95": prices[0] * 95 // 100}
    samples = {str(r): {} for r in SLOTS} if decode else None
    for r in SLOTS:
        if r < n:
            data["returns"][str(r)] += 1
    for key, cap in caps.items():
        first, origins = labels(prices, cap)
        panel = data["caps"][key]
        panel["eligible"] += bool(first)
        for r in SLOTS:
            row = panel["schedules"][str(r)]
            result = outcome(prices, times, cap, first, r) if first else None
            if first:
                row[result] += 1
            if r >= n:
                continue
            if decode:
                samples[str(r)][key] = result == "live"
            if not 0 < prices[r] <= cap:
                continue
            # A two-point heuristic is credited for reaching a real live
            # episode even when its inferred over-limit time is inaccurate.
            origin = origins[r]
            valid = origin and times[r] - times[origin - 1] <= AGE
            kind = "first" if result == "live" else "later" if valid else "false"
            row["amount_only"] += 1
            if kind != "first":
                row["amount_only_" + kind] += 1
            if prices[0] > cap and times[r] - times[0] <= AGE:
                row["pair_" + kind] += 1
                row["pair_wrong_high"] += bool(valid and origin != 1)
    if decode:
        for r in SLOTS:
            if r < n:
                formats(
                    data["parsed"][str(r)],
                    list(zip(times[: r + 1], prices[: r + 1], strict=True)),
                    caps,
                    samples[str(r)],
                )


def finish(data):
    for panel in data["caps"].values():
        for row in panel["schedules"].values():
            # From return onwards both arms receive all subsequent slots.
            row["strict_by_end"] = row["future"]
            row["history_by_end"] = row["future"] + row["live"]
            row["pair_by_end"] = row["future"] + row["pair_first"]
    return data


def measure():
    data = empty()
    products = 0
    for slots in previous.products():
        products += 1
        for times, pairs, _ in previous.prior.watches(slots):
            score(
                data,
                times,
                [sum(pair) if pair else 0 for pair in pairs],
                products <= SUBSET,
            )
    need(products == previous.PRODUCTS)
    return check(
        {
            "sources": sources(),
            "products": products,
            "parsed_products": SUBSET,
            **finish(data),
        }
    )


def control():
    demo = empty()
    times = [101 + 3600 * i for i in range(8)]
    score(demo, times, [100, 120, 93, 92, 98, 97, 97, 96], True)
    score(demo, times, [100, 0, 92, 120, 90, 91, 93, 91], True)
    score(demo, times[:2], [100, 94], True)
    finish(demo)
    a = demo["caps"]["100"]["schedules"]
    b = demo["caps"]["95"]["schedules"]
    need(
        a["2"]["live"] == 1 and a["2"]["future"] == 1 and a["2"]["history_by_end"] == 2
    )
    need(b["2"]["pair_first"] == b["2"]["pair_false"] == b["2"]["unobserved"] == 1)
    need(a["3"]["live"] == 1 and a["7"]["aged"] == 2)
    need(b["7"]["above"] == 1)


def check(data):
    control()
    exact(data["sources"], sources())
    need(data["products"] == 963 and data["parsed_products"] == 32)
    population = previous.read()["population"]
    n = data["registrations"]
    need(
        n == population["registrations"]
        and data["caps"]["100"]["eligible"] == population["claims"]
    )
    last = n
    for r in SLOTS:
        slot = str(r)
        returns = data["returns"][slot]
        need(0 < returns <= last)
        last = returns
        sample = data["parsed"][slot]
        need(0 < sample["pairs"] <= returns)
        for mode in ("current", "history"):
            html, structured = sample[mode]["html"], sample[mode]["json"]
            need(min(html["bytes"], structured["bytes"]) > 0)
            for c in ("95", "100"):
                need(html[c] == structured[c] <= sample["pairs"])
                if mode == "current":
                    need(html[c] == 0)
        for key in ("95", "100"):
            panel = data["caps"][key]
            row = panel["schedules"][slot]
            need(all(type(v) is int and v >= 0 for v in row.values()))
            need(sum(row[k] for k in REASONS) == panel["eligible"] <= n)
            need(row["unobserved"] <= n - returns)
            need(
                row["amount_only"]
                == row["live"] + row["amount_only_later"] + row["amount_only_false"]
                <= returns
            )
            need(
                row["pair_later"] <= row["amount_only_later"]
                and row["pair_false"] <= row["amount_only_false"]
            )
            need(
                row["pair_first"] <= row["live"]
                and row["pair_wrong_high"] <= row["pair_first"] + row["pair_later"]
            )
            need(row["strict_by_end"] == row["future"])
            need(row["history_by_end"] == row["future"] + row["live"])
            need(row["pair_by_end"] == row["future"] + row["pair_first"])
            need(sample["history"]["html"][key] <= row["live"])
            if key == "100" or r == 7:
                need(row["pair_first"] + row["pair_later"] + row["pair_false"] == 0)
            if r == 7:
                need(row["future"] == 0)
    return data


def read():
    raw = FILE.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(data) == raw)
    return check(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as file:
            file.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(doc, measure())
    for cap, panel in doc["caps"].items():
        for slot, row in panel["schedules"].items():
            print(
                cap,
                slot,
                panel["eligible"],
                row["strict_by_end"],
                row["pair_by_end"],
                row["history_by_end"],
            )
