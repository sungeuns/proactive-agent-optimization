"""Revisit a previously chosen hourly retail watch panel, retaining gaps."""

import argparse
import itertools
from collections import Counter
from pathlib import Path

from tools import offerwatch_catch_pages as pages
from tools.lantern_latch_pulse_gap_window_overlap_run import AGE

from . import catch_carry_history as prior
from . import catch_totals as panel
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-pages-retail.json"
PLAN = "b1294544f0a5f470f1c04af35cd73f806d4c5a62d95a08a169731bb61dd172dd"
PIN = "fbe7b4384744739705af5f1a246a59fbb786b0bf83d4e2bd967f4eac50f8d12e"
HOUR = 3600
START = 1700000000


def sources():
    need(digest((ROOT / "research/catch-pages-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(code.count(mark) == 1)
    return {
        "plan": PLAN,
        "input": panel.sources(),
        "reader": digest(Path(pages.__file__).read_bytes()),
        "script": digest(code.replace(mark, b'PIN = ""')),
    }


def table(n, value):
    return [START + HOUR * n, {"BOOK": value} if value else {}]


def check_window(cap, raw, a, b, was_registered):
    """Project only this window. Any review at a preceding visit has been taken."""
    watch = {"series": "Store", "sku": "BOOK", "cap": cap, "stop": START + HOUR * 169}
    events = []
    at = START + HOUR * b

    def send(seq, now):
        text = pages.publish("Store", seq).decode()
        events.append(["sync", now, seq[-1][0], text])

    # A previous nonempty observation still counts as enrolment after an absence.
    if was_registered and not raw[a]:
        last = max(i for i in range(a) if raw[i])
        send([table(last, raw[last])], START + HOUR * last)
        send([table(last, raw[last]), table(a, 0)], START + HOUR * a)
    else:
        send([table(a, raw[a])], START + HOUR * a)
    for j in range(a + 1, b + 1):
        send([table(j - 1, raw[j - 1]), table(j, raw[j])], at)
    events.extend([["take", at + 1, at], ["take", at + 1, at]])
    result = pages.inspect({"watch": watch, "events": events})
    need(result["status"] == "ok")
    first, second = result["results"][-2:]
    exact(second, {"status": "empty"})
    if first["status"] == "empty":
        return None
    exact([first["status"], first["total"], first["observed"]], ["review", raw[b], at])
    return (first["over_at"] - START) // HOUR + 1


def observe(r, raw, cap, starts, first, period, phase):
    for start in starts:
        if start == 1:
            continue
        end = start + (phase - start) % period
        r["entries"] += 1
        if end >= len(raw):
            r["unvisited"] += 1
        elif not all(0 < x <= cap for x in raw[start : end + 1]):
            r["ended"] += 1
        elif (end - start + 1) * HOUR + 1 > AGE:
            r["too_old"] += 1
        elif first > max(0, end - period):
            r["no_baseline"] += 1
        else:
            r["eligible"] += 1

    # Every adjacent visit pair capable of producing any inferred crossing,
    # including pairs that only seem to cross because of an intervening absence.
    for end in range(phase, len(raw), period):
        if not 0 < raw[end] <= cap:
            continue
        a = max(0, end - period)
        left = raw[a]
        if not left > cap and not any(a < t <= end for t in starts):
            continue
        valid = next(
            (
                t
                for t in reversed(starts)
                if a < t <= end and all(0 < v <= cap for v in raw[t : end + 1])
            ),
            None,
        )
        expected = (
            valid
            if valid and (end - valid + 1) * HOUR + 1 <= AGE and first <= a
            else None
        )
        actual = check_window(cap, raw, a, end, first <= a)
        exact(actual, expected)
        r["tested"] += 1
        if expected == 1:
            continue
        if expected:
            r["pages"] += 1
            # The four most recent hourly observations include the saved visit.
            t = end
            while t > a and 0 < raw[t] <= cap:
                t -= 1
            need(raw[t] > cap and t + 1 == expected and end - t < 4)
            r["four"] += 1
            if not left:
                r["previous_missing"] += 1
            elif left <= cap:
                r["reentry"] += 1
        if left > cap:
            if expected:
                r["endpoints"] += 1
            if (end - a) * HOUR + 1 <= AGE:
                if expected:
                    r["now"] += 1
                    if end == a + 1:
                        r["adjacent"] += 1
                else:
                    r["unproved"] += 1


def trial(year):
    _, shops = panel.load(year)
    modes = {i: Counter() for i in (1, 2, 3)}
    count = early = 0
    for cap, raw in itertools.chain.from_iterable(shops):
        count += 1
        if not max(raw) > cap or not any(0 < x <= cap for x in raw):
            continue
        starts = [
            t for t in range(1, len(raw)) if raw[t - 1] > cap and 0 < raw[t] <= cap
        ]
        early += int(1 in starts)
        first = next(i for i, v in enumerate(raw) if v)
        for period, r in modes.items():
            for phase in range(1, period + 1):
                observe(r, raw, cap, starts, first, period, phase)
    return {
        "watches": count,
        "initial": early,
        "modes": {str(k): dict(v) for k, v in modes.items()},
    }


def check(doc):
    exact(doc["sources"], sources())
    ref = prior.read()["retail"]
    exact(sorted(doc["retail"]), sorted(ref))
    exact(sum(r["watches"] for r in doc["retail"].values()), 49562)
    for year, detail in doc["retail"].items():
        exact(sorted(detail["modes"]), ["1", "2", "3"])
        for mode, counts in detail["modes"].items():
            row = Counter(counts)
            exact(row["entries"], ref[year]["entries"] * int(mode))
            exact(
                row["entries"],
                sum(
                    row[x]
                    for x in (
                        "eligible",
                        "no_baseline",
                        "too_old",
                        "ended",
                        "unvisited",
                    )
                ),
            )
            exact(row["pages"], row["eligible"])
            exact(row["four"], row["pages"])
            exact(
                row["pages"],
                row["endpoints"] + row["previous_missing"] + row["reentry"],
            )
            need(
                row["tested"]
                >= row["pages"]
                >= row["endpoints"]
                >= row["now"]
                >= row["adjacent"]
                >= 0
            )
    return doc


def run():
    return check(
        {"sources": sources(), "retail": {str(y): trial(y) for y in panel.MEMBERS}}
    )


def read():
    raw = FILE.read_bytes()
    doc = pages.decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(run(), doc)
    for y, d in doc["retail"].items():
        print(y, d["watches"], d["modes"]["2"]["pages"])
