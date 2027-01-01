"""Measure conditional history bodies and same-information drop notifications.

All bodies are generated offline. One receiver already knows the 20-item
dictionary and weekly opening. Headers are sensitivity assumptions, not a
network trace, provider bill, or evidence of a user seeing an offer.
"""

import argparse
import hashlib
import json
import zlib
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from itertools import pairwise
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_packet as packet

ref, trigger, base = packet.ref, packet.trigger, packet.base
MAIN, EXTRA, YEARS = ref.MAIN, ref.EXTRA, ref.YEARS
WEEK = ref.WEEK
STEM = ref.field.STEM + "-meter"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "4ea8f6fc9251859a6b71700b21415f8603f83b2bb6c7929036efc337391ccd5d"
PIN = "a02d8dfd69e3db3c9629577a93280cdf4b0bf9524c75bfc5bb31bbcfdc94f9e7"
CREDIT = packet.CREDIT | {
    "changes": "French diesel paths as simulated prices in complete 20-item catalogs. First catalogs are subsets. Actual conditional history and drop payload lengths, hypothetical per-message overhead. No network or real alerts."
}
HEADERS = (0, 64, 256, 1024)
ARMS = ("hours_1", "hours_3", "weekly", "packet")
KEYS = {
    "hours_1": "hours_1",
    "hours_3": "hours_3",
    "weekly": "w0_d0",
    "packet": "w60_d0",
}
COUNTS = ("stations", "catalogs", "weeks", "episodes", "changes", "drops")
FIELDS = (
    "requests",
    "unchanged",
    "found",
    "within3h",
    "with_hourly",
    "with_three",
    "history_raw",
    "history_bytes",
    "sent",
    "binary_raw",
    "binary_bytes",
    "html_raw",
    "html_bytes",
)
TABLE = "<table><tr><th>상품<th>주간 초<th>변경 전<th>변경 후"


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS},
    }


def frame(index, second, old, new):
    require(0 <= index < 20 and 1 <= second <= WEEK and 0 < old != new > 0)
    return index.to_bytes(2) + second.to_bytes(4) + old.to_bytes(5) + new.to_bytes(5)


def table(rows):
    """Compact UTF-8 HTML fragment with optional cell and row end tags omitted."""
    return (
        TABLE
        + "".join(
            f"<tr><td>{i}<td>{t}<td>{old:,}원<td>{new:,}원" for i, t, old, new in rows
        )
        + "</table>"
    ).encode()


def unpack(html):
    """Round-trip the exact small table produced here, not arbitrary web pages."""
    text = html.decode()
    require(text.startswith(TABLE) and text.endswith("</table>"))
    parts = text[len(TABLE) : -8].split("<tr><td>")
    require(parts[0] == "")
    result = bytearray()
    for row in parts[1:]:
        i, t, a, b = row.split("<td>")
        require(a.endswith("원") and b.endswith("원"))
        result.extend(
            frame(
                int(i),
                int(t),
                int(a[:-1].replace(",", "")),
                int(b[:-1].replace(",", "")),
            )
        )
    return bytes(result)


def size(body):
    """zlib's gzip wrapper includes the complete gzip header and trailer."""
    # A 16-byte frame is already shorter than the gzip header and trailer.
    if len(body) <= 18:
        return len(body)
    return min(len(body), len(zlib.compress(body, level=6, wbits=31)))


def wire(arm, h, html=False, exchange=False):
    """Count headers once per direction, or once per round trip as a sensitivity."""
    require(type(h) is int and h >= 0)
    signal = arm["html_bytes" if html else "binary_bytes"]
    messages = arm["sent"] + arm["requests"] * (1 if exchange else 2)
    return arm["history_bytes"] + signal + h * messages


def history(arm, edits, visits):
    """A change is due in the first response at or after it. Other reads are 304s."""
    bodies = {}
    for t, raw in edits:
        at = visits[bisect_left(visits, t)]
        bodies.setdefault(at, bytearray()).extend(raw)
    arm["requests"] += len(visits)
    arm["unchanged"] += len(visits) - len(bodies)
    arm["history_raw"] += sum(map(len, bodies.values()))
    arm["history_bytes"] += sum(map(size, bodies.values()))


def pushes(arm, bundles, caps):
    """Every public delivery is metered, even if the receiving device does not read."""
    arrivals = []
    for at, body in bundles:
        rows = []
        crossing = False
        for j in range(0, len(body), 16):
            raw = body[j : j + 16]
            t, eligible = trigger.receive(raw, caps)
            require(t <= at)
            crossing |= eligible
            rows.append(
                (
                    int.from_bytes(raw[:2]),
                    t,
                    int.from_bytes(raw[6:11]),
                    int.from_bytes(raw[11:]),
                )
            )
        html = table(rows)
        require(unpack(html) == body)
        arm["sent"] += 1
        arm["binary_raw"] += len(body)
        arm["binary_bytes"] += size(body)
        arm["html_raw"] += len(html)
        arm["html_bytes"] += size(html)
        if crossing and at < WEEK:
            arrivals.append(at)
    return ref.schedule(arrivals, hold=0, capped=True)


def score_week(p, stations, week):
    c = p["counts"]
    arms = p["arms"]
    (drops, crossings), episodes = packet.rhythm.observations(stations, week)
    caps = [prices[0] - 20 for _, prices in stations]
    rows = []
    for i, (times, prices) in enumerate(stations):
        path = packet.rhythm.poll.years.events.week(
            times, prices, base.START + week * WEEK
        )
        for (_, old), (t, new) in pairwise(path):
            rows.append((t, i, old, new))
    edits, signals = [], []
    for t, i, old, new in sorted(rows):
        raw = frame(i, t, old, new)
        edits.append((t, raw))
        if old > new:
            signals.append((t, raw))
    frames = [b for _, b in signals]
    require(frames == list(trigger.messages(stations, week)))
    require([t for t, _ in signals] == sorted(drops))
    require([t for t, b in signals if trigger.receive(b, caps)[1]] == sorted(crossings))
    c["weeks"] += 1
    c["episodes"] += len(episodes)
    c["changes"] += len(edits)
    c["drops"] += len(frames)
    visits = {
        "hours_1": packet.PERIODIC["hours_1"],
        "hours_3": packet.PERIODIC["hours_3"],
        "weekly": pushes(arms["weekly"], signals, caps),
        "packet": pushes(arms["packet"], packet.pack(frames, 60), caps),
    }
    scores = {k: ref.seen(episodes, v) for k, v in visits.items()}
    for k, queries in visits.items():
        a = arms[k]
        history(a, edits, queries)
        found, seen = scores[k]
        a["found"] += found
        a["within3h"] += len(seen)
        a["with_hourly"] += len(seen & scores["hours_1"][1])
        a["with_three"] += len(seen & scores["hours_3"][1])


def batch(p, stations):
    require(len(stations) == 20)
    p["counts"]["stations"] += 20
    p["counts"]["catalogs"] += 1
    for week in range(4, 24):
        score_week(p, stations, week)


def reconcile(full, rest, prior):
    """Add back the last partial catalog for comparison to the original study."""
    residual = packet.blank()
    if rest:
        packet.batch(residual, rest)
    for arm, key in KEYS.items():
        a, tail, previous = full["arms"][arm], residual[key], prior[key]
        for field in ref.FIELDS:
            k = "with_hourly" if field == "both_within3h" else field
            require(a[k] + tail[field] == previous[field])
        if arm == "packet":
            require(a["sent"] + tail["sent"] == previous["sent"])
            require(a["binary_raw"] + tail["bytes"] == previous["bytes"])


def panel(year):
    support = dict.fromkeys(ref.field.SUPPORT, 0)
    p = blank()
    group = []
    for times, raw in ref.field.histories(year, YEARS[year], support):
        prices = packet.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw
        group.append((times, prices))
        if len(group) == 20:
            batch(p, group)
            if p["counts"]["catalogs"] == 1:
                p["first20"] = deepcopy(p)
            group = []
    require(p["counts"]["stations"] + len(group) == support["selected"])
    reconcile(p, group, packet.read()["panels"][year])
    return p


def totals(doc, selected=MAIN, sample=False):
    """Default is every complete group in the main years. First groups are nested."""
    selected = tuple(selected)
    require(
        selected and len(set(selected)) == len(selected) and set(selected) <= set(YEARS)
    )
    panels = [doc["panels"][y] for y in selected]
    if sample:
        panels = [p["first20"] for p in panels]
    result = {k: sum(p["counts"][k] for p in panels) for k in COUNTS}
    result["arms"] = {}
    for name in ARMS:
        a = {k: sum(p["arms"][name][k] for p in panels) for k in FIELDS}
        a["missed"] = result["episodes"] - a["found"]
        a["late"] = a["found"] - a["within3h"]
        a["changed"] = a["requests"] - a["unchanged"]
        a["request_bytes"] = 0
        a["messages"] = 2 * a["requests"] + a["sent"]
        result["arms"][name] = a
    return result


def sensitivity(t):
    """Rows follow HEADERS. The common response format never changes."""
    return {
        k: {
            fmt + ("_exchange" if exchange else ""): [
                wire(a, h, html=fmt == "html", exchange=exchange) for h in HEADERS
            ]
            for fmt in (("binary", "html") if a["sent"] else ("binary",))
            for exchange in (False, True)
        }
        for k, a in t["arms"].items()
    }


def check_group(p, stations):
    c = p["counts"]
    base.counts(c, COUNTS)
    require(c["stations"] == stations == 20 * c["catalogs"] and c["weeks"] == stations)
    require(c["episodes"] <= c["drops"] <= c["changes"])
    arms = p["arms"]
    require(set(arms) == set(ARMS))
    for k, a in arms.items():
        base.counts(a, FIELDS)
        require(a["history_bytes"] <= a["history_raw"] == 16 * c["changes"])
        require(0 <= a["requests"] - a["unchanged"] <= c["changes"])
        require(a["within3h"] <= a["found"] <= c["episodes"])
        for baseline, overlap in (
            ("hours_1", "with_hourly"),
            ("hours_3", "with_three"),
        ):
            both, other = a[overlap], arms[baseline]["within3h"]
            require(both <= min(a["within3h"], other))
            require(a["within3h"] + other - both <= c["episodes"])
            if baseline == k:
                require(both == a["found"] == a["within3h"])
        if k in packet.PERIODIC:
            require(a["requests"] == c["weeks"] * len(packet.PERIODIC[k]))
            require(
                not any(
                    a[f]
                    for f in (
                        "sent",
                        "binary_raw",
                        "binary_bytes",
                        "html_raw",
                        "html_bytes",
                    )
                )
            )
        else:
            require(c["weeks"] <= a["requests"] <= 15 * c["weeks"])
            require(a["requests"] - c["weeks"] <= min(c["episodes"], a["sent"]))
            require(a["sent"] <= c["drops"])
            require(a["binary_bytes"] <= a["binary_raw"] == 16 * c["drops"])
            require(a["html_bytes"] <= a["html_raw"])
    require(
        arms["hours_3"]["with_hourly"]
        == arms["hours_1"]["with_three"]
        == arms["hours_3"]["within3h"]
    )
    require(arms["weekly"]["sent"] == c["drops"])


def check(doc):
    require(
        set(doc) == {"plan", "credit", "reference", "panels", "headers", "wire_bytes"}
    )
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(doc["credit"] == CREDIT and doc["reference"] == packet.PIN)
    require(doc["panels"].keys() == YEARS.keys() and doc["headers"] == list(HEADERS))
    prior = trigger.read()["panels"]
    for year, p in doc["panels"].items():
        require(set(p) == {"counts", "arms", "first20"})
        trigger.more.check_subset(blank(), p["first20"], {k: p[k] for k in blank()})
        check_group(p, prior[year]["counts"]["stations"] // 20 * 20)
        check_group(p["first20"], 20)
    require(
        doc["wire_bytes"]
        == {
            name: sensitivity(totals(doc, years))
            for name, years in (("main", MAIN), ("extra", EXTRA))
        }
    )
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    doc = {
        "plan": PLAN_SHA,
        "credit": CREDIT,
        "reference": packet.PIN,
        "panels": panels,
        "headers": list(HEADERS),
    }
    doc["wire_bytes"] = {
        name: sensitivity(totals(doc, years))
        for name, years in (("main", MAIN), ("extra", EXTRA))
    }
    return check(doc)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for years in (MAIN, EXTRA):
        result = totals(doc, years)
        print(result)
        print(HEADERS, sensitivity(result))
