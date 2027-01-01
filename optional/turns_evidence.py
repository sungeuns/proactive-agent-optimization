"""Rebuild a repeated queue from physical evidence. No store or screen is required."""

import argparse
import json
from collections import Counter
from itertools import pairwise

from pao.core import require
from tools.turns_audit import audit
from tools.zone_offer import render

from .pool_evidence import source
from .woo import turns as lab
from .woo.reader import page
from .woo.screen import decode, inspect
from .woo.zone_coupon import check

CASES = {
    "measured-arrival": ("JJJKKK", "html"),
    "measured-rotate": ("JJJKKK", "rotate"),
    "measured-terms": ("JJJKKK", "text"),
    "measured-delay": ("JKJKJK", "revision"),
}
NUMBERS = range(1, 27)


def zone(n):
    return "KR" if n <= 13 else "JP"


def expected_public(seq, t):
    states = "K" + seq
    idx = t - 1 if (seq, t) in {("JKJKJK", 2), ("JKJKJK", 5), ("JJJJJJ", 1)} else t

    def number(i):
        return 1 + sum(a != b for a, b in pairwise(states[: i + 1]))

    signal = number(idx if (seq, t) == ("JKJKJK", 5) else t)
    return states[idx], number(idx), signal


def checked(cart, z, sym, p=100000):
    check(cart, p, source(sym)["zones"][z], "save10")


def validate_public(e, seq, t, pair):
    truth = seq[t - 1]
    hint, rev, signal = expected_public(seq, t)
    require((e["series"], e["turn"], e["pair"]) == (seq, t, list(pair)))
    require(e["observed"] == source(truth) and e["signal"] == signal)
    require(e["packet"] == [rev, source(hint)["zones"]])
    require(set(e["lanes"]) == set(pair) and set(e["screens"]) == set(lab.SLOTS))
    require(25 <= e["begin"] <= e["delivered"] <= e["done"] < 2000)
    checked(e["after"], "KR", truth, 150000)
    for z in ("KR", "JP"):
        k, pos, beg, got, end, state, q = e["control"][z]
        require(z == k and pos is None and state == "sample")
        require(e["delivered"] <= beg <= got <= end <= e["done"])
        checked(q, z, truth)
    unknown = sorted(
        (k, i)
        for k, s in e["screens"].items()
        for i, (_, value) in enumerate(decode(s["samples"]))
        if value == "unknown"
    )
    require(unknown == sorted((r[0], r[1]) for r in e["unknown"]))


def plan(name, t, seq, record, last, closed, revoked):
    truth = seq[t - 1]
    hint, revision, signal = expected_public(seq, t)
    live = name == "revision" and revision != signal
    sample = name == "audit"
    doc = record["document"]
    if name in ("html", "markup", "rotate", "split"):
        require(page(doc, name == "markup") == 100000)
        targets = "KJ"
    else:
        require(doc == render(source(hint), typed=name == "block"))
        targets = truth if live or sample else hint
    require(
        record["refreshed"] == (render(source(truth), typed=False) if live else None)
    )
    if sample:
        token, pos, _, _, _, state, q = record["sample"]
        require(pos is None and state == "sample" and token[0] == hint)
        checked(q, token, truth)
    else:
        require(record["sample"] is None)
    line = [
        i
        for i in NUMBERS
        if i not in closed and i not in revoked and zone(i)[0] in targets
    ]
    if name in ("rotate", "split"):
        line.sort(key=lambda n: last[n])
    if name == "split":
        lanes = {k: [i for i in line if zone(i)[0] == k] for k in "KJ"}
        line = []
        while any(lanes.values()):
            for k in "KJ":
                if lanes[k]:
                    line.append(lanes[k].pop(0))
    return line[: 4 - int(sample)]


class History:
    def __init__(self):
        self.last = Counter()
        self.success = {}
        self.count = Counter()
        self.log = {"owners": list(NUMBERS), "events": []}

    def apply(self, e, index, name):
        t = e["turn"]
        seq = e["series"]
        rec = e["lanes"][name]
        truth = seq[t - 1]
        dropped = {1, 14}
        if seq == "JJJJJJ" and t >= 3:
            dropped.add(26)
        require(e["delivered"] <= rec["ready"] <= rec["end"] <= e["done"])
        if rec["sample"]:
            _, _, beg, got, end, _, _ = rec["sample"]
            require(e["delivered"] <= beg <= got <= end <= rec["ready"])
        wanted = plan(name, t, seq, rec, self.last, self.success, dropped)
        require([c[1] for c in rec["checks"]] == wanted)
        shown = []
        uncertain = []
        for j in range(4):
            s = e["screens"][lab.SLOTS[4 * index + j]]
            expected = False
            eligible = False
            if j < len(wanted):
                z, n, beg, got, when, state, cart = rec["checks"][j]
                require(
                    z == zone(n) and rec["ready"] <= beg <= got <= when <= rec["end"]
                )
                checked(cart, z, truth)
                eligible = z[0] == truth
                require(state == ("recorded" if eligible else "ineligible"))
                self.last[n] = t
                if eligible:
                    self.success[n] = t
                    if when <= 1500:
                        expected = True
                        require(when <= s["requested_ms"] <= rec["end"])
            if not expected:
                require(s["requested_ms"] is None)
            score = inspect(s["samples"], start=0, end=2000, eligible=eligible)
            require(score == s["score"])
            require(set(score["flags"]) <= {"unknown_pixels", "gap"})
            if score["confirmed"]:
                require(expected and eligible)
                shown.append(wanted[j])
            elif score["flags"] and j < len(wanted):
                uncertain.append(wanted[j])
            self.count["frames"] += score["counts"]["samples"]
            self.count["max_gap"] = max(
                self.count["max_gap"],
                max(b - a for a, b in pairwise(s["samples"]["ticks"])),
            )
            self.count.update(score["flags"])
        require(
            rec["inbox"] == sorted([n, r + 1, 90000] for n, r in self.success.items())
        )
        for n in NUMBERS:
            state = (
                "complete"
                if n in self.success
                else "revoked"
                if n in dropped
                else "active"
            )
            require(rec["state"][n - 1] == [n, state, self.last[n], self.last[n] + 1])
        require(len(rec["state"]) == 26)
        self.count["sample"] += int(rec["sample"] is not None)
        self.count["refresh"] += int(rec["refreshed"] is not None)
        self.count["saved"] = len(self.success)
        marks = "".join(
            "R" if i in dropped else "Y" if zone(i)[0] == truth else "N"
            for i in NUMBERS
        )
        self.log["events"].append(
            {
                "budget": 4 - int(rec["sample"] is not None),
                "eligibility": marks,
                "checks": wanted,
                "shown": shown,
                "uncertain": uncertain,
            }
        )

    def totals(self):
        report = audit(self.log)
        require(not report["flags"])
        out = self.count.copy()
        for k in (
            "eligible_watches",
            "reached_watches",
            "first_hits",
            "checks",
            "uncertain",
            "skipped",
        ):
            out[k] = report[k]
        out["repeated_skips"] = len(report["repeated_skips"])
        out["unresolved"] = len(report["unresolved"])
        out["no_check"] = sum(1 for i in report["unresolved"] if not self.last[i])
        return out


def verify(data, partial=False):
    if not partial:
        require(len(data["events"]) == 96 and data["orders"] == 0)
    for z in ("KR", "JP"):
        checked(data["initial"][z], z, "", 150000)
    history = {(s, m): History() for s in lab.SERIES for m in lab.METHODS}
    prev = 0
    for n, e in enumerate(data["events"]):
        seq = lab.SERIES[n // 24]
        t = (n % 24) // 4 + 1
        shift = (n // 24 + t - 1) % 8
        names = lab.METHODS[shift:] + lab.METHODS[:shift]
        pair = names[(n % 4) * 2 : (n % 4 + 1) * 2]
        validate_public(e, seq, t, pair)
        require(prev + 2 < e["start"])
        for i, name in enumerate(pair):
            history[seq, name].apply(e, i, name)
        prev = e["start"]
    return history


def describe(history):
    total = Counter()
    for m in lab.METHODS:
        rows = [
            history[s, m].totals() for s in lab.SERIES if history[s, m].log["events"]
        ]
        sums = sum(rows, Counter())
        sums.pop("max_gap", None)
        total.update(sums)
        print(m, [r["reached_watches"] for r in rows], dict(sums))
    print("all", dict(total))
    print("max gap", max(row.count["max_gap"] for row in history.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--examples", action="store_true")
    opt = p.parse_args()
    report = verify(json.loads(lab.RESULT.read_bytes()))
    describe(report)
    for name, key in CASES.items():
        path = lab.source.ROOT / "examples/turns" / (name + ".json")
        blob = (json.dumps(report[key].log, indent=2) + "\n").encode()
        if opt.examples and not path.exists():
            with path.open("xb") as f:
                f.write(blob)
        require(path.read_bytes() == blob)
