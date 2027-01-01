"""Time-forward test of a single independent timer racing a private match request."""

import argparse
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

from tools.sale_times import unique

from . import catch_wake_history as previous
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-scout-history.json"
PLAN = ROOT / "research/catch-scout-history-plan.ko.md"
PLAN_SHA = "9297b89a0d920e87952f34957d2d696c4da3060b0adb0883ff9ea7eace97a243"
FIT_SHA = "e84113b942806d68d6f91ed5e0e4a446457ad6a849231d3759b975b14f5a8b37"
PIN = "03b592aaedd6f59c04363c723af998568d3ba579209675c563544e83c41a3100"
SPLIT = 1441065600
CAPS = ("100", "95")
LOST = previous.LOST


def bins():
    return {p: Counter() for p in CAPS}


def raw(training_only=False):
    early, late = [], []
    train, test = Counter(), Counter()
    for slots in previous.base.previous.products():
        early.append(bins())
        late.append([bins() for _ in range(4)])
        for times, pairs, _ in previous.base.previous.prior.watches(slots):
            if times[0] < SPLIT:
                need(times[-1] < SPLIT)
                previous.observe(times, pairs, train, early[-1])
            elif not training_only:
                previous.observe(times, pairs, test, late[-1][times[0] // 28800 % 4])
    need(len(early) == 963)
    return train, early, test, late


def gains(cells):
    one = two = g = 0
    for (*_, valid, reason), n in cells.items():
        if reason in LOST:
            if valid & 1:
                one += n
            if valid & 2:
                two += n
                # A backup gains every d2-live loss and d2-only delayed match.
                g += n * (1 + (valid == 2))
    return one, two, g


def rows(cells):
    return [[*key, n] for key, n in sorted(cells.items())]


def fit(train, early):
    selected = {}
    doc = {"population": train, "caps": {}}
    N = train["registrations"]
    for p in CAPS:
        cells = Counter()
        products = []
        for i, item in enumerate(early):
            cells.update(item[p])
            products.append((sum(item[p].values()), gains(item[p])[2], i))
        one, two, G = gains(cells)
        ordered = sorted(
            products, key=lambda v: Fraction(v[1] * N + 64 * G, v[0] + 64), reverse=True
        )
        chosen = set()
        total = count = 0
        for n, g, i in ordered:
            if g and 20 * (total + n) <= N:
                chosen.add(i)
                total += n
                count += g
        selected[p] = chosen
        doc["caps"][p] = {
            "fixed_1": one,
            "fixed_2": two,
            "fixed": "fixed_1" if one > two else "fixed_2",
            "gain4": G,
            "chosen_products": len(chosen),
            "chosen_registrations": total,
            "chosen_gain4": count,
            "selection_sha": digest(canonical(sorted(chosen))),
            "counts": rows(cells),
        }
    return doc, selected


def freeze():
    train, early, _, _ = raw(True)
    doc, _ = fit(train, early)
    print(digest(canonical(doc)))
    for p, c in doc["caps"].items():
        print(p, {k: v for k, v in c.items() if k != "counts"})


ARMS = ("fixed_1", "fixed_2", "private", "independent", "same_channel", "learned")
CONDITIONS = ("ideal", "loss", "lag", "disconnected", "mixed")
MIXED = ("ideal", "ideal", "lag", "loss")
FIELDS = (
    "alarms",
    "requests",
    "lost",
    "delayed",
    "merged",
    "collisions",
    "cancelled",
    "blocked_alarms",
    "attempts",
    "unchecked",
    "missing_quote",
    "no_match",
    "late_expired",
    "late_unknown",
    "early",
    "sooner",
    "rescued",
    *LOST,
    "won_vs_fixed",
    "lost_vs_fixed",
    "won_vs_private",
    "lost_vs_private",
)


def route(key, method, condition):
    _, selected, observed, known, _, valid, reason = key
    # The d2 timer is armed before any signals. No policy sees the outage.
    alarm = (
        1
        if method == "fixed_1"
        else 2
        if method in ("fixed_2", "independent") or (method == "learned" and selected)
        else 0
    )
    requested = 0
    if not method.startswith("fixed"):
        if valid & 1:
            requested = 1
        elif valid & 2 or method == "same_channel":
            requested = 2
    events = []
    if alarm:
        events.append("alarms")
        if condition == "disconnected":
            events.append("blocked_alarms")
            alarm = 0
    arrival = requested
    if requested:
        events.append("requests")
        if condition in ("loss", "disconnected"):
            events.append("lost")
            arrival = 0
        elif condition == "lag":
            events.append("delayed")
            arrival += 1
            if arrival == 3:
                events.append("merged")
                arrival = 0
    if arrival and alarm:
        events.append("collisions" if arrival == alarm else "cancelled")
    at = arrival or alarm
    if not at:
        return events
    events.append("attempts")
    bit = 1 << (at - 1)
    if not observed & bit:
        events.append("unchecked")
    elif not known & bit:
        events.append("missing_quote")
    elif not valid & bit:
        events.append("no_match")
    else:
        events.append("early")
        if reason == "live":
            events.append("sooner")
        else:
            need(reason in LOST)
            events.extend(("rescued", reason))
    if arrival and condition == "lag" and not valid & bit:
        events.append("late_expired" if known & bit else "late_unknown")
    return events


def blend(a, b, num, den):
    return {k: a[k] * num + b[k] * (den - num) for k in a}


def scenario(name, cells, pop, fixed, ordinary, missed, selected):
    N = pop["registrations"]
    phases = 4 if name == "mixed" else 1
    arms = {m: dict.fromkeys(FIELDS, 0) for m in ARMS}
    by_phase = []
    for i in range(phases):
        rescued = dict.fromkeys(ARMS, 0)
        for key, n in cells.items():
            condition = MIXED[(i + key[0]) % 4] if name == "mixed" else name
            events = {m: route(key, m, condition) for m in ARMS}
            for m, row in arms.items():
                for k in events[m]:
                    row[k] += n
                win = "rescued" in events[m]
                rescued[m] += n * win
                for ref, label in ((fixed, "fixed"), ("private", "private")):
                    if win != ("rescued" in events[ref]):
                        row[("won" if win else "lost") + "_vs_" + label] += n
        by_phase.append(rescued)
    for m, row in arms.items():
        helper = not m.startswith("fixed")
        row["signals"] = pop["signals"] * phases * helper
        row["signal_bytes"] = pop["signal_bytes"] * phases * helper
        row["weight"] = phases
        row["first_by_end"] = row["rescued"] + ordinary * phases
    for key, num, den in (("uniform_5", 1, 20), ("uniform_matched", selected, N)):
        arms[key] = blend(arms["independent"], arms["private"], num, den)
    for m, row in arms.items():
        w = row["weight"]
        need(0 <= row["rescued"] <= w * missed)
        need(row["rescued"] == sum(row[k] for k in LOST))
        need(row["early"] == row["sooner"] + row["rescued"])
        need(
            row["attempts"]
            == row["early"] + row["unchecked"] + row["missing_quote"] + row["no_match"]
            <= N * w
        )
        need(
            row["attempts"]
            == row["alarms"]
            + row["requests"]
            - sum(
                row[k]
                for k in ("lost", "blocked_alarms", "merged", "cancelled", "collisions")
            )
        )
        for ref, label in ((fixed, "fixed"), ("private", "private")):
            need(
                row["rescued"]
                == arms[ref]["rescued"] * (w // phases)
                + row["won_vs_" + label]
                - row["lost_vs_" + label]
            )
    need(arms["independent"]["attempts"] == arms[fixed]["attempts"])
    need(arms["same_channel"]["rescued"] == arms["private"]["rescued"])
    need(
        arms["learned"]["lost_vs_private"]
        == arms["independent"]["lost_vs_private"]
        == 0
    )
    need(arms["learned"]["alarms"] == selected * phases)
    if name == "ideal":
        need(arms["independent"]["rescued"] == arms["private"]["rescued"] == missed)
    if name in ("loss", "lag"):
        need(arms["independent"]["rescued"] == arms["fixed_2"]["rescued"])
    if name == "disconnected":
        need(not any(row["attempts"] for row in arms.values()))
    return {"arms": arms, "rescued_by_phase": by_phase}


def panel(cells, pop, fixed):
    counts = Counter()
    selected = 0
    for (phase, flag, *_, reason), n in cells.items():
        need(phase in range(4) and flag in (0, 1))
        counts[reason] += n
        selected += n * flag
    need(sum(counts.values()) == pop["registrations"])
    ordinary = counts["live"] + counts["future"]
    missed = sum(counts[k] for k in LOST)
    one, two, _ = gains(cells)
    return {
        "eligible": ordinary + missed,
        "ordinary_first": ordinary,
        "missing_first": missed,
        "ordinary_outcomes": counts,
        "chosen_registrations": selected,
        "trained_fixed": fixed,
        "best_fixed": "fixed_1" if one > two else "fixed_2",
        "scenarios": {
            k: scenario(k, cells, pop, fixed, ordinary, missed, selected)
            for k in CONDITIONS
        },
    }


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    prior = previous.sources()
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "reader": digest(Path(previous.__file__).read_bytes()),
        "wake": previous.PIN,
        "archive": prior["archive"],
        "credit": prior["credit"]
        | {
            "changes": "Chronological evaluation of independent timers. Simulation only, no observed wakes."
        },
        "window": prior["window"],
        "split_utc": "2015-09-01",
        "age_seconds": prior["age_seconds"],
        "plan": PLAN_SHA,
        "fit": FIT_SHA,
        "units": "Divide every arm count by its weight. Mixed phases are equally weighted. Uniform arms are expectations. Signals include both observed slots even after a successful early check.",
    }


def measure():
    train, early, test, late = raw()
    model, chosen = fit(train, early)
    need(digest(canonical(model)) == FIT_SHA)
    caps = {}
    for p in CAPS:
        cells = Counter()
        for i, group in enumerate(late):
            for phase, bucket in enumerate(group):
                for key, n in bucket[p].items():
                    cells[phase, int(i in chosen[p]), *key] += n
        caps[p] = {
            "counts": rows(cells),
            "report": panel(cells, test, model["caps"][p]["fixed"]),
        }
    return check(
        {
            "sources": sources(),
            "training": model,
            "population": test,
            "caps": caps,
            "training_columns": previous.read()["columns"],
            "test_prefix": ["utc_block_mod_4", "prearmed_product"],
        }
    )


def control():
    # Simultaneous alarm and match, one lost d1-only opportunity, a missed
    # quote at d2, and an already-recoverable first episode.
    early = (0, 1, 3, 3, 2, 2, "aged")
    stale = (0, 1, 3, 3, 1, 1, "above")
    unknown = (0, 1, 3, 1, 1, 1, "missing")
    current = (0, 0, 3, 3, 1, 3, "live")
    check = panel(
        Counter([early, stale, unknown, current]),
        {"registrations": 4, "signals": 8, "signal_bytes": 88},
        "fixed_1",
    )
    need(check["eligible"] == 4 and check["ordinary_first"] == 1)
    perfect = check["scenarios"]["ideal"]["arms"]["independent"]
    need(
        perfect["collisions"] == 1
        and perfect["cancelled"] == 3
        and perfect["attempts"] == 4
    )
    lag = check["scenarios"]["lag"]["arms"]["independent"]
    need(
        lag["late_expired"]
        == lag["late_unknown"]
        == lag["rescued"]
        == lag["merged"]
        == 1
    )
    need(check["scenarios"]["mixed"]["arms"]["learned"]["won_vs_private"] == 2)


def unpack(rows_):
    cells = {tuple(row[:-1]): row[-1] for row in rows_}
    exact(rows(cells), rows_)
    need(all(type(n) is int and n > 0 for n in cells.values()))
    return cells


def check(doc):
    control()
    exact(doc["sources"], sources())
    ref = previous.read()
    exact(doc["training_columns"], ref["columns"])
    exact(doc["test_prefix"], ["utc_block_mod_4", "prearmed_product"])
    fit_doc = doc["training"]
    need(digest(canonical(fit_doc)) == FIT_SHA)
    train = fit_doc["population"]
    test = doc["population"]
    exact(Counter(test) + Counter(train) + Counter(products=963), ref["population"])
    exact(sorted(doc["caps"]), list(CAPS))
    for p, item in doc["caps"].items():
        policy = fit_doc["caps"][p]
        before = unpack(policy["counts"])
        one, two, g = gains(before)
        need((one, two, g) == (policy["fixed_1"], policy["fixed_2"], policy["gain4"]))
        need(policy["fixed"] == ("fixed_1" if one > two else "fixed_2"))
        need(20 * policy["chosen_registrations"] <= train["registrations"])
        after = unpack(item["counts"])
        pooled = Counter(before)
        for (_, _, *key), n in after.items():
            pooled[tuple(key)] += n
        exact(rows(pooled), ref["caps"][p]["counts"])
        need(sum(k[2].bit_count() * n for k, n in after.items()) == test["signals"])
        exact(item["report"], panel(after, test, policy["fixed"]))
        mixed = item["report"]["scenarios"]["mixed"]["arms"]
        need(mixed["independent"]["won_vs_private"] == gains(after)[2])
        need(
            mixed["learned"]["won_vs_private"]
            == gains({k: n for k, n in after.items() if k[1]})[2]
        )
    return doc


def read():
    data = FILE.read_bytes()
    doc = json.loads(data, object_pairs_hook=unique)
    need(digest(data) == PIN and canonical(doc) == data)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--fit", action="store_true")
    args.add_argument("--measure", action="store_true")
    args.add_argument("--replay", action="store_true")
    opts = parser.parse_args()
    if opts.fit:
        freeze()
        raise SystemExit
    if opts.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if opts.replay:
            exact(measure(), doc)
    print(doc["population"])
    for pct, item in doc["caps"].items():
        r = item["report"]
        print(
            pct, r["eligible"], r["ordinary_first"], r["trained_fixed"], r["best_fixed"]
        )
        for label, a in r["scenarios"]["mixed"]["arms"].items():
            print(
                label,
                *(
                    round(a[k] / a["weight"], 3)
                    for k in (
                        "alarms",
                        "requests",
                        "attempts",
                        "rescued",
                        "first_by_end",
                    )
                ),
            )
