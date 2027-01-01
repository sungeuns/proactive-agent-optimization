"""Offline day-level replays of a downward-total feed and weekly catch-up."""

import argparse
import json
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from . import lantern_peak_panel as panel

OUT = panel.OUT.with_name("lantern-peak-wake.json")
PLAN = panel.PLAN.with_name("lantern-peak-wake-plan.ko.md")
PLAN_PIN = "220dc5a24e82574143025909fe6a8cc1f098c3e1328c8e027bf14139c25fd632"
PIN = "e303dfc7992233dbcbb518fc01592a3b81074dd2ecc9efdb9db9ad0d0b5ef61d"
WEEKS = (7, 14, 21)
PHASES = (1, 2, 3, 4)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent wake-up evidence")


def weekly(totals, states, cap, delivered):
    """Public weekly history. Only the last weekly price or a notified crossing resets the cursor."""
    cursor = 0
    inside = totals[0] <= cap
    recovered = set()
    for day in WEEKS:
        signals = [t for t in delivered if cursor < t <= day]
        if signals:
            cursor = max(signals)
            inside = True
        state = states[day]
        over = any(i > max(cursor, state.cuts[2]) and v > cap for i, v in state.turns)
        current = totals[day] <= cap
        if current and (not inside or over):
            recovered.add(day)
        cursor = day
        inside = current
    return recovered


def track(rows):
    require(len(rows) == 22 and len({r[2:] for r in rows}) == 1)
    totals, states = panel.histories(rows)
    cap = totals[0] * 95 // 100
    ids, counts = panel.windows(totals, cap)
    entries = {d for d in range(1, 22) if ids[d] == d}
    first_weeks = {}
    for day in WEEKS:
        if ids[day] is not None:
            first_weeks.setdefault(ids[day], day)
    drops = []
    motion = Counter(tracks=1, daily=21, weekly=3)
    for day in range(1, 22):
        unit = rows[day][0] != rows[day - 1][0]
        fee = rows[day][1] != rows[day - 1][1]
        changed = unit or fee
        lower = totals[day] < totals[day - 1]
        motion.update(
            unit_only=int(unit and not fee),
            fee_only=int(fee and not unit),
            both=int(unit and fee),
            pair_changes=int(changed),
            total_changes=int(totals[day] != totals[day - 1]),
            offset=int(changed and totals[day] == totals[day - 1]),
            rises=int(totals[day] > totals[day - 1]),
        )
        if lower:
            drops.append(day)
            motion[
                "drop_" + ("both" if unit and fee else "unit" if unit else "fee")
            ] += 1
    # Signal processing uses only the adjacent public pair and the private budget.
    direct = {d for d in drops if totals[d] <= cap < totals[d - 1]}
    require(direct == entries and counts[-1] == len(entries))
    require(weekly(totals, states, cap, set()) == set(first_weeks.values()))
    motion.update(
        drops=len(drops),
        tracks_with_drop=int(bool(drops)),
        entries=len(entries),
        week_open=len(first_weeks),
        week_expired=len(entries) - len(first_weeks),
        week_on_start=sum(d == w for d, w in first_weeks.items()),
        week_wait=sum(w - d for d, w in first_weeks.items()),
        week_peak_rows=sum(
            sum(i > states[d].cuts[2] for i, _ in states[d].turns) for d in WEEKS
        ),
    )
    phases = {}
    for phase in PHASES:
        lost = set(drops[phase - 1 :: 4])
        delivered = set(drops) - lost
        signals = direct & delivered
        missed = entries - signals
        recover = weekly(totals, states, cap, signals)
        expected = {w for d, w in first_weeks.items() if d in missed}
        require(recover == expected)
        sent = sorted(signals | recover)
        labels = [ids[d] for d in sent]
        require(None not in labels)
        duplicates = len(sent) - len(set(labels))
        saved = {ids[d] for d in recover}
        require(saved == missed.intersection(first_weeks) and not duplicates)
        overlap = delivered.intersection(WEEKS)
        today = sum(d == ids[d] for d in recover)
        phases[str(phase)] = Counter(
            lost=len(lost),
            received=len(delivered),
            crossed=len(signals),
            missed=len(missed),
            same_day_inputs=len(overlap),
            combined_checks=len(delivered | set(WEEKS)),
            recovered=len(recover),
            recovered_at_start=today,
            late=len(recover) - today,
            wait=sum(d - ids[d] for d in recover),
            expired=len(entries - set(labels)),
            candidates=len(sent),
            duplicates=duplicates,
            already_sent=len(signals.intersection(first_weeks)),
            tracks_missed=int(bool(missed)),
            tracks_expired=int(len(set(labels)) < len(entries)),
        )
    return motion, phases


class Sample:
    def __init__(self):
        self.motion = Counter()
        self.phases = {str(p): Counter() for p in PHASES}
        self.sellers = set()
        self.products = set()

    def add(self, code, seller, rows):
        motion, phases = track(rows)
        self.motion.update(motion)
        self.sellers.add(seller)
        self.products.add(code)
        for key, c in phases.items():
            self.phases[key].update(c)

    def dump(self):
        return {
            "motion": self.motion,
            "phases": self.phases,
            "sellers": len(self.sellers),
            "products": len(self.products),
        }


def replay(path):
    # Observe the existing selector without forking its calendar or exclusion rules.
    reference = panel.verify()
    samples = {}
    original_analyze = panel.analyze
    original_record = panel.Period.record

    def observe(stream, run):
        sample = Sample()

        def record(period, code, seller, rows, base):
            if tuple(period.schedules) == panel.HORIZONS[run][21]:
                require(len(rows) == 22 and sum(rows[0][:2]) == base)
                sample.add(code, seller, rows)
            return original_record(period, code, seller, rows, base)

        with patch.object(panel.Period, "record", record):
            result = original_analyze(stream, run)
        samples[run] = sample.dump()
        return result

    with patch.object(panel, "analyze", observe):
        reproduced = panel.source(path)
    require(
        panel.prior.canonical(reproduced) == panel.prior.canonical(reference["source"])
    )
    return samples


def check(sample, reference, period):
    c = Counter(sample["motion"])
    require(
        sample["sellers"] == period["sellers"]
        and sample["products"] == period["products"]
    )
    require(c["tracks"] == reference["tracks"] and c["entries"] == reference["started"])
    require(
        c["week_open"] == reference["open_at_visit"]
        and c["week_expired"] == reference["expired"]
    )
    require(c["weekly"] == reference["visits"] and c["daily"] == c["tracks"] * 21)
    require(
        c["pair_changes"]
        == c["unit_only"] + c["fee_only"] + c["both"]
        == c["total_changes"] + c["offset"]
    )
    require(c["rises"] + c["drops"] == c["total_changes"] <= c["daily"])
    require(c["drop_both"] + c["drop_unit"] + c["drop_fee"] == c["drops"])
    require(
        sum((i - 1) * n for i, _, _, _, _, _, n in period["depth"])
        == c["total_changes"]
    )
    require(
        sum((j - 1) * n for _, j, _, _, _, _, n in period["depth"]) == c["pair_changes"]
    )
    require(set(sample["phases"]) == set(map(str, PHASES)))
    pooled = Counter()
    for p in sample["phases"].values():
        require(all(type(v) is int and v >= 0 for v in p.values()))
        require(p["lost"] + p["received"] == c["drops"])
        require(p["crossed"] + p["missed"] == c["entries"])
        require(
            p["combined_checks"] == p["received"] + c["weekly"] - p["same_day_inputs"]
        )
        require(
            p["recovered"]
            == p["recovered_at_start"] + p["late"]
            == c["week_open"] - p["already_sent"]
        )
        require(p["late"] <= p["wait"] <= p["late"] * 6)
        require(
            p["duplicates"] == 0 and p["candidates"] == p["crossed"] + p["recovered"]
        )
        require(
            p["expired"]
            == p["missed"] - p["recovered"]
            == c["entries"] - p["candidates"]
        )
        pooled.update(p)
    require(pooled["lost"] == c["drops"] and pooled["missed"] == c["entries"])
    require(
        pooled["recovered"] == c["week_open"] and pooled["expired"] == c["week_expired"]
    )
    require(
        pooled["recovered_at_start"] == c["week_on_start"]
        and pooled["wait"] == c["week_wait"]
    )
    return pooled


def package(data):
    require(panel.patrol.digest(PLAN) == PLAN_PIN)
    doc = panel.verify()
    require(set(data) == set(doc["results"]))
    totals = {
        k: check(
            sample,
            doc["results"][k]["21"]["schedules"]["7"]["5"],
            doc["source"]["panels"][k]["periods"]["21"],
        )
        for k, sample in data.items()
    }
    return {
        "credit": {
            **doc["credit"],
            "changes": "Aggregated daily total drops, missed signals and weekly recovery. No offer rows or IDs.",
        },
        "reference_sha256": panel.PIN,
        "plan_sha256": PLAN_PIN,
        "samples": data,
        "sum_of_four_phases": totals,
    }


def verify(path=None):
    require(panel.patrol.digest(OUT) == PIN)
    data = replay(path) if path else json.loads(OUT.read_bytes())["samples"]
    report = package(data)
    require(panel.prior.canonical(report) == OUT.read_bytes())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=panel.patrol.CACHE)
    doc = verify(parser.parse_args().replay)
    for key, sample in doc["samples"].items():
        c = sample["motion"]
        print(
            "verified",
            key,
            c["tracks"],
            "watches",
            c["drops"],
            "downward notifications",
            c["entries"],
            "starts",
        )


if __name__ == "__main__":
    main()
