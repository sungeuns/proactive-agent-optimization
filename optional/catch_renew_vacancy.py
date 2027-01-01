"""Replay partial Woo release-path coverage. No network, store, or personal data."""

import hashlib
import json
import sys
from dataclasses import dataclass

from . import catch_renew_unhold as base

ROOT = base.ROOT
PLAN = ROOT / "research/catch-renew-vacancy-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-vacancy.json"
PLAN_PIN = "6a44cb04f3ca01b136d9ac4f3a7f54d84e34fa4e58c719417843eb0a58113c9d"
PIN = "cb84fb5ffad875c80b21ab0f84f511eb06d454e9a475d9b7e8cd3a8134dda792"
MODES = ("instant", "lag", "lost", "mixed")
# Cadence, fallback scope, recover from a durable release log.
RULES = {
    "poll1": (1, "poll", False),
    "poll2": (2, "poll", False),
    "timer": (0, "none", False),
    "events": (0, "none", False),
    "all2": (2, "all", False),
    "all3": (3, "all", False),
    "all6": (6, "all", False),
    "log2": (2, "none", True),
    "gap2": (2, "gap", False),
    "both2": (2, "gap", True),
    "both3": (3, "gap", True),
    "both6": (6, "gap", True),
    "wrong2": (2, "wrong", True),
    "both1": (1, "gap", True),  # post hoc sensitivity after the one-tick losses
}
LABELS = ("timely", "late", "miss", "blocked", "closed")
COSTS = ("checks", "logs", "wakes", "tries")
FIELDS = LABELS + COSTS
SLOTS = tuple(range(1, 85))


def require(test):
    if not test:
        raise ValueError("Vacancy replay mismatch")


@dataclass(frozen=True)
class Lane:
    # Only the current seller observation is made available at a check.
    views: tuple  # (is free, advertised active expiry or None)
    events: tuple  # (tick, direct), unique within a SKU in this fixture
    truth: tuple  # held out until scoring


def actual(doc):
    base.audit(doc)
    raw = doc["raw"]
    lanes = []
    for j, k in enumerate(base.KEYS):
        views, events, truth = [], [], []
        for tick in raw["ticks"]:
            snap = tick["receipt"][j]
            views.append((snap[3] == 0, base.expiry(snap, raw["base"])))
            truth.append(tick["cart"][j + 1][2] == 201)
            for name, key, *_ in tick["events"]:
                if name == "cancel20" and key[0] == k:
                    events.append((tick["tick"], False))
            for kind, key, *_ in tick["acts"]:
                if kind == "direct" and key[0] == k:
                    events.append((tick["tick"], True))
        require(len({i for i, _ in events}) == len(events))
        lanes.append(Lane(tuple(views), tuple(events), tuple(truth)))
    return tuple(lanes)


def generated(i):
    seed = hashlib.sha256(f"vacancy-v1:{i}".encode()).digest()
    lanes = []
    for role in sorted(range(8), key=seed.__getitem__):
        x = seed[8 + role]
        end = 85
        expiry = 60
        changed = None
        if role == 0:
            start = 3 + x % 50
            events = [(start, False)]
        elif role == 1:
            start = 3 + x % 54
            events = [(start, True)]
        elif role == 2:
            changed = 6 + x % 9
            start = changed + 9 + x % 6
            expiry = 120
            events = [(changed, False), (start, False)]
        elif role == 3:
            changed = 20
            start = expiry = 65 + x % 19
            events = []
        elif role == 4:
            start = 60
            events = []
        elif role == 5:
            changed = 60
            start = 62 + x % 20
            expiry = 120
            events = [(start, True)]
        elif role == 6:
            start = expiry = 120
            events = []
        else:
            start = 3 + x % 51
            changed = end = start + 1 + seed[16] % 4
            expiry = 120
            events = [(start, True)]
        truth = tuple(start <= t < end for t in range(85))
        views = tuple(
            (ok, None if ok else 60 if changed is not None and t < changed else expiry)
            for t, ok in enumerate(truth)
        )
        lanes.append(Lane(views, tuple(events), truth))
    return tuple(lanes)


def signals(lane, rule, phase, mode, covered):
    """Only recorded events can reach the independent replay path."""
    period, scope, log = RULES[rule]
    if scope == "poll":
        return {}
    arrivals = {}
    for pos, (tick, direct) in enumerate(lane.events):
        if direct and (not covered or rule == "timer"):
            continue
        if mode != "lost":
            delay = {
                "instant": 0,
                "lag": 3,
                "mixed": 3 if direct else (0 if pos else 16),
            }[mode]
            for t in (
                (tick + delay, tick + delay + 1) if mode == "mixed" else (tick + delay,)
            ):
                if t <= 84:
                    arrivals.setdefault(t, set()).add(tick)
        if log:
            t = tick + (phase - tick) % period
            if t <= 84:
                arrivals.setdefault(t, set()).add(tick)
    return arrivals


def select(lane, rule, phase, mode, covered, reported):
    period, scope, log = RULES[rule]
    require(mode in MODES and 0 <= phase < max(1, period))
    push = signals(lane, rule, phase, mode, covered)
    alarm = None if scope == "poll" else lane.views[0][1]
    sweep = scope in ("poll", "all") or (scope in ("gap", "wrong") and not reported)
    seen = set()
    reads = logs = 0
    for t in SLOTS:
        regular = period and t % period == phase
        if log and regular:
            logs |= 1 << t
        arrived = push.get(t)
        new = bool(arrived and arrived - seen)
        if new:
            seen.update(arrived)
        if not (new or (alarm is not None and t >= alarm) or (regular and sweep)):
            continue
        reads |= 1 << t
        free, due = lane.views[t]
        if free:
            return t, reads, logs
        if scope != "poll":
            alarm = due
    return None, reads, logs


def score(lane, pick):
    first = next((i for i, ok in enumerate(lane.truth) if ok), None)
    if pick is None:
        return "closed" if first is None else "miss"
    if not lane.truth[pick]:
        return "blocked"
    return "timely" if pick < first + 3 else "late"


def variants(lanes, rule, phase, mode):
    """Precompute equivalent single-SKU cases; no cross-SKU prediction."""
    table = []
    for lane in lanes:
        by_state = []
        for covered, reported in (
            [(0, 0), (1, 1), (0, 1), (1, 0)] if rule == "wrong2" else [(0, 0), (1, 1)]
        ):
            pick, reads, logs = select(lane, rule, phase, mode, covered, reported)
            by_state.append((pick, reads, logs, score(lane, pick)))
        table.append(by_state)
    return table


def index(mask, j, rule):
    yes = (mask >> j) & 1
    if rule == "wrong2" and yes != ((mask >> ((j - 1) % 8)) & 1):
        return 2 + yes
    return yes


def evaluate(table, rule, mask, detail=False):
    reads = logs = checks = tries = 0
    results = dict.fromkeys(LABELS, 0)
    picks = {}
    for j, row in enumerate(table):
        pick, r, h, label = row[index(mask, j, rule)]
        reads |= r
        logs |= h
        checks += r.bit_count()
        tries += pick is not None
        results[label] += 1
        if detail:
            picks[base.KEYS[j]] = [pick, label, r.bit_count()]
    results.update(
        checks=checks,
        logs=logs.bit_count(),
        wakes=(logs | reads).bit_count(),
        tries=tries,
    )
    if detail:
        return {
            "counts": results,
            "sku": picks,
            "read_times": [t for t in SLOTS if reads >> t & 1],
            "log_times": [t for t in SLOTS if logs >> t & 1],
        }
    return results


def empty():
    return {
        "runs": 0,
        "full": 0,
        "min_timely": 7,
        "max_checks": 0,
        "sum": dict.fromkeys(FIELDS, 0),
    }


def add(cell, record):
    cell["runs"] += 1
    cell["full"] += record["timely"] == 7 and record["blocked"] == 0
    cell["min_timely"] = min(cell["min_timely"], record["timely"])
    cell["max_checks"] = max(cell["max_checks"], record["checks"])
    for key in FIELDS:
        cell["sum"][key] += record[key]


def scan(lanes, mode, groups, example=False):
    traces = {}
    for rule, (period, *_) in RULES.items():
        runs = []
        for phase in range(max(1, period)):
            table = variants(lanes, rule, phase, mode)
            for mask in range(256):
                n = mask.bit_count()
                if n in groups:
                    add(groups[n][rule], evaluate(table, rule, mask))
            if example:
                runs.append(evaluate(table, rule, 15, True))  # ABCD registered
        if example:
            traces[rule] = runs
    return traces


def group():
    return {rule: empty() for rule in RULES}


def package():
    require(base.sha(PLAN.read_bytes()) == PLAN_PIN)
    lanes = actual(base.read())
    observed = {}
    examples = {}
    for mode in MODES:
        groups = {n: group() for n in range(9)}
        examples[mode] = scan(lanes, mode, groups, True)
        observed[mode] = list(groups.values())
    stress = group()
    widths = [group() for _ in range(4)]
    for i in range(32):
        fixture = generated(i)
        w = min(sum(l.truth) for l in fixture if any(l.truth))
        scan(fixture, "lost", {4: widths[w - 1]})
    for width in widths:
        for name, item in width.items():
            total = stress[name]
            total["runs"] += item["runs"]
            total["full"] += item["full"]
            total["min_timely"] = min(total["min_timely"], item["min_timely"])
            total["max_checks"] = max(total["max_checks"], item["max_checks"])
            for field in FIELDS:
                total["sum"][field] += item["sum"][field]
    return {
        "source": base.PIN,
        "posthoc": ["both1"],
        "plan": PLAN_PIN,
        "replay": observed,
        "example_abcd": examples,
        "stress": stress,
        "by_width": widths,
    }


def read():
    data = OUT.read_bytes()
    require(base.sha(data) == PIN)
    return json.loads(data)


def audit(data):
    require(base.encode(data) == base.encode(package()))
    return data["replay"]["lost"][4]["both2"], data["stress"]["both2"]


if __name__ == "__main__":
    if sys.argv[1:] == ["--rebuild"]:
        sys.stdout.buffer.write(base.encode(package()))
    elif len(sys.argv) == 1:
        print(audit(read()))
    else:
        raise SystemExit(
            "Usage: python3 -B -m optional.catch_renew_vacancy [--rebuild]"
        )
