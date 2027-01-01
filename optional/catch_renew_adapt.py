"""Offline, chronological allocation of second visits with paid support feedback."""

import argparse
import json
from collections import defaultdict
from datetime import date
from functools import lru_cache
from typing import NamedTuple

from . import catch_renew_patchy_memory as m

p, c = m.p, m.c
check, sha, encode = c.check, c.sha, c.encode
OUT = c.OUT.with_name("catch-renew-adapt.json")
PLAN = c.PLAN.with_name("catch-renew-adapt-plan.ko.md")
PIN = "f176ca8fb7c090701e59860b4688d07994b3cc6db523e9d0c96647fa656c6292"
RESULT = "037da48cb87b3b7b737528db0b6fc007de4e314d896a09a7c89127e45f6b3273"
CASES = (*m.CASES, "mid")
SWITCH = 10
ARMS = ("memory", "learn", "normal", "known", "wrong", "repair", "refresh")
EXTRA = ("signup", "cold")
GROUPS = ("cold", "lost", "gained", "same", "mid")
METRICS = ("timely", "hit", "outside")


class Booking(NamedTuple):
    key: int
    joined: int
    early: int
    last: int
    bucket: int
    partial: bool
    trained: bool
    signup: int
    prior: int
    regular: int
    early_price: int
    scores: tuple


@lru_cache(maxsize=65536)
def potential(values, visits):
    """Counterfactual scores used only after scheduling. Any gap excludes scoring."""
    if not all(values):
        return (0, 0) + ((0, 0, 0),) * 8
    ledger = p.records(values, ())
    dates = c.eligible(values, values[0])
    scores = [1, int(bool(dates))]
    for first in (0, 1):
        for last in (0, 1):
            reports = tuple(
                None if missing else ledger[t]
                for t, missing in zip(visits, (first, last), strict=True)
            )
            for n in (1, 2):
                chosen = p.decide(values, visits[-n:], reports[-n:])[0][2]
                scores.append(p.grade(chosen, ledger, dates)[:3])
    return tuple(scores)


def last_before(dates, cut):
    return max((t for t in dates if t < cut), default=-1)


def bookings(days, panels, memory, slots, namespace=None):
    def digest(value):
        return sha(encode((namespace, value) if namespace else value))

    # Everyone has the same paid final visits, including incomplete registrations.
    # Only those strictly in the past may teach a new reservation.
    due = defaultdict(set)
    normals = defaultdict(set)
    inventory = {}
    pending = []
    for i, day in enumerate(days[:-7]):
        wd = day.weekday()
        a, b = slots["two"][wd]
        check(0 < a < b <= 7 and slots["one"][wd] == [b])
        for key, price in panels[i].items():
            if price <= 0:
                continue
            if key not in inventory:
                inventory[key] = (
                    len(inventory),
                    int(digest(key), 16) % 4,
                    int(digest(("shift", key)), 16) % 10 == 0,
                    key in memory,
                )
            pending.append((key, i, a, b))
            amount = panels[i + b].get(key, 0)
            if amount:
                due[key].add(i + b)
                if amount < 0:
                    normals[key].add(i + b)
    rows = []
    for key, i, a, b in pending:
        item, bucket, partial, trained = inventory[key]
        values = tuple(row.get(key, 0) for row in panels[i : i + 8])
        rows.append(
            Booking(
                item,
                i,
                i + a,
                i + b,
                bucket,
                partial,
                trained,
                last_before(due[key], i),
                last_before(due[key], i + a),
                last_before(normals[key], i + a),
                values[a],
                potential(values, (a, b)),
            )
        )
    orders = []
    for j in range(4):
        dates = defaultdict(list)
        for n, (key, i, a, _) in enumerate(pending):
            dates[i + a].append((digest((key, days[i].isoformat(), j)), n))
        orders.append({t: [n for _, n in sorted(dates[t])] for t in sorted(dates)})
    return rows, orders


def blocked(case, position, partial, t, switch=SWITCH):
    move = (
        case == "swap"
        or (case == "partial" and partial)
        or (case == "mid" and t >= switch)
    )
    return int((position + move) % 4 == 0)


def bits(data):
    # One bit per byte. Boolean operations retain pairing over all registrations.
    return int.from_bytes(data, "little")


def group(trained, before, start, last):
    if start != last:
        return "mid"
    if not trained:
        return "cold"
    if before == last:
        return "same"
    return "lost" if last else "gained"


def state(rows, case, shift, switch=SWITCH):
    # Positions encode exogenous support, never exposed as a customer-facing hint.
    n = len(rows)
    env = {
        k: bytearray(n)
        for k in (
            "memory",
            "signup",
            "learn",
            "normal",
            "known",
            "wrong",
            "repair",
            "refresh",
            "cold",
            "actual",
        )
    }
    strata = {k: bytearray(n) for k in GROUPS}
    truth = [bytearray(n) for _ in range(6)]
    for i, r in enumerate(rows):
        pos = (r.bucket + shift) % 4
        before = int(pos == 0)

        def at(t, position=pos, partial=r.partial):
            return blocked(case, position, partial, t, switch)

        enrolled, first, last = at(r.joined), at(r.early), at(r.last)
        wrong = blocked(case, pos + 1, r.partial, r.joined, switch)
        # Ranks 0,4 denote observed unsupported/supported. 1,3 are training
        # memory. 2 is indeterminate, resolved by rotation or the day quota.
        old = 1 if before else 3
        if not r.trained:
            old = 2
        now = 4 - 4 * at(r.prior) if r.prior >= 0 else old
        env["memory"][i] = old
        env["learn"][i] = now
        env["signup"][i] = 4 - 4 * at(r.signup) if r.signup >= 0 else old
        env["normal"][i] = 4 - 4 * at(r.regular) if r.regular >= 0 else old
        env["known"][i] = 4 - 4 * enrolled
        env["wrong"][i] = 4 - 4 * wrong
        env["repair"][i] = now if r.prior >= 0 else 4 - 4 * wrong
        env["refresh"][i] = (
            now if r.prior >= max(0, r.early - 2) else 4 - 4 * at(r.early - 1)
        )
        env["cold"][i] = now if now != 2 else 4 - 4 * at(r.early - 1)
        env["actual"][i] = 4 - 4 * first
        strata[group(r.trained, before, enrolled, last)][i] = 1
        location = 2 + first * 4 + last * 2
        for j in range(3):
            truth[j][i] = r.scores[location][j]
            truth[j + 3][i] = r.scores[location + 1][j]
    return env, {k: bits(v) for k, v in strata.items()}, tuple(map(bits, truth))


def quota(rows, order, env, arm, cycle):
    selected = bytearray(len(rows))
    updates = {}
    adaptive = arm in ("learn", "normal", "repair", "refresh")
    consult = len(rows) if arm in ("known", "wrong", "repair") else 0
    for t, indices in order.items():
        ranks = [[] for _ in range(5)]
        for i in indices:
            rank = env[arm][i]
            if adaptive:
                r = rows[i]
                prior = r.regular if arm == "normal" else r.prior
                stamp, hint = updates.get(r.key, (-1, None))
                recent = max(stamp, prior)
                if arm == "refresh" and recent < max(0, t - 2):
                    consult += 1
                elif stamp > prior:
                    rank = hint
            ranks[rank].append(i)
        allowance = (len(indices) + cycle) // 4
        picks = [i for tier in ranks for i in tier][:allowance]
        check(len(picks) == allowance)
        # Commit all decisions for this date before inspecting any paid result.
        for i in picks:
            selected[i] = 1
            if adaptive:
                r = rows[i]
                if r.early_price and (arm != "normal" or r.early_price < 0):
                    updates[r.key] = (t, env["actual"][i])
    return bits(selected), consult


def paired(a, b):
    # Candidate-only discoveries vs candidates the other policy found later.
    at, ah, _ = a
    bt, bh, _ = b
    return {
        "plus": (at & ~bt).bit_count(),
        "minus": (bt & ~at).bit_count(),
        "new": (at & ~bh).bit_count(),
        "lost": (bt & ~ah).bit_count(),
        "hit_gain": (ah & ~bh).bit_count(),
        "hit_loss": (bh & ~ah).bit_count(),
    }


def add(dst, src):
    for k, v in src.items():
        dst[k] = dst.get(k, 0) + v


def tally(report, arms, strata, truth, eligible, complete):
    outcomes = {}
    for name, (picks, consult) in arms.items():
        scores = tuple((truth[i] & ~picks) | (truth[i + 3] & picks) for i in range(3))
        outcomes[name] = scores
        target = report.setdefault("arms", {}).setdefault(name, {})
        add(
            target,
            {
                "extras": picks.bit_count(),
                "consult": consult,
                **{k: v.bit_count() for k, v in zip(METRICS, scores, strict=True)},
            },
        )
    for name, row in outcomes.items():
        add(report["arms"][name], paired(row, outcomes["learn"]))
    for name, base in (("learn", "memory"), ("repair", "wrong")):
        add(
            report.setdefault(name + "_vs_" + base, {}),
            paired(outcomes[name], outcomes[base]),
        )
    for name, membership in strata.items():
        target = report.setdefault("strata", {}).setdefault(name, {})
        add(
            target,
            {
                "eligible": (eligible & membership).bit_count(),
                "complete": (complete & membership).bit_count(),
                "enrolled": membership.bit_count(),
            },
        )
        restricted = {
            k: tuple(v & membership for v in row) for k, row in outcomes.items()
        }
        for arm in ("memory", "learn", "known", "wrong", "repair", "refresh"):
            scores = restricted[arm]
            add(
                target.setdefault(arm, {}),
                {
                    "timely": scores[0].bit_count(),
                    **paired(scores, restricted["learn"]),
                },
            )


def score(rows, orders):
    eligible = bits(bytes(r.scores[1] for r in rows))
    complete = bits(bytes(r.scores[0] for r in rows))
    report = {}
    consultations = {
        "known": len(rows),
        "wrong": len(rows),
        "repair": len(rows),
        "refresh": sum(r.prior < max(0, r.early - 2) for r in rows),
        "cold": sum(not r.trained and r.prior < 0 for r in rows),
    }
    blind = [bits(bytes(int((r.bucket + j) % 4 == 0) for r in rows)) for j in range(4)]
    for case in CASES:
        trial = {"common": {}, "quota": {}}
        totals = {k: bytearray(len(rows)) for k in ARMS + EXTRA}
        for shift in range(4):
            env, strata, truth = state(rows, case, shift)
            fixed = {}
            for name, total in totals.items():
                sure = bits(env[name].translate(bytes((1, 1, 0, 0, 0)) + bytes(251)))
                unsure = bits(env[name].translate(bytes((0, 0, 1, 0, 0)) + bytes(251)))
                fixed[name] = (sure, unsure)
                # Four independent rotations allocate exactly four extra
                # visits per booking across all support/independent positions.
                for i, rank in enumerate(env[name]):
                    total[i] += (4, 4, 1, 0, 0)[rank]
            for j, order in enumerate(orders):
                shared = {
                    k: (yes | (uncertain & blind[j]), consultations.get(k, 0))
                    for k, (yes, uncertain) in fixed.items()
                }
                bounded = {k: quota(rows, order, env, k, j) for k in ARMS}
                tally(trial["common"], shared, strata, truth, eligible, complete)
                tally(trial["quota"], bounded, strata, truth, eligible, complete)
        check(all(set(v) == {4} for v in totals.values()))
        report[case] = trial
    return report


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "memory": m.RESULT,
        "training": c.pins()["training"],
        "test": c.ext.INPUT_SHA,
    }


def load(namespace=None):
    check(sources()["plan"] == PIN)
    slots = p.frozen()
    c.notice.verify()
    meta, training = c.notice.load("supplement")
    stored = json.loads(c.notice.OUT.read_bytes())["groups"]["supplement"]
    check(all(meta[k] == stored[k] for k in meta))
    memory = {key for row in training for key, v in row.items() if v < 0}
    check(max(meta["schedule"]) < min(c.ext.LATER))
    manifest, _ = c.ext.read()
    entries = [c.ext.plate(day, 0) for day in c.ext.LATER]
    check(encode([x[2] for x in entries]) == encode(manifest["files"][-len(entries) :]))
    return bookings(
        [date.fromisoformat(d) for d in c.ext.LATER],
        [r[0] for r in entries],
        memory,
        slots,
        namespace,
    )


def replay():
    rows, orders = load()
    dates = {
        c.ext.LATER[t]: {
            "due": len(indices),
            "quotas": [(len(indices) + j) // 4 for j in range(4)],
        }
        for t, indices in orders[0].items()
    }
    counts = {
        "enrolled": len(rows),
        "complete": sum(r.scores[0] for r in rows),
        "eligible": sum(r.scores[1] for r in rows),
    }
    return validate(
        {
            "sources": sources(),
            "counts": counts,
            "dates": dates,
            "rotations": 16,
            "reads": 20 * len(rows),
            "scenarios": score(rows, orders),
        }
    )


def audit_pair(pair, row, base, n):
    check(row["timely"] - base["timely"] == pair["plus"] - pair["minus"])
    check(row["hit"] - base["hit"] == pair["hit_gain"] - pair["hit_loss"])
    check(0 <= pair["new"] <= min(pair["plus"], pair["hit_gain"]))
    check(0 <= pair["lost"] <= min(pair["minus"], pair["hit_loss"]))
    check(pair["plus"] <= row["timely"] and pair["minus"] <= base["timely"])
    check(base["timely"] + pair["plus"] <= n and base["hit"] + pair["hit_gain"] <= n)
    check(pair["hit_gain"] <= row["hit"] and pair["hit_loss"] <= base["hit"])


def validate(doc):
    check(doc["sources"] == sources() and doc["sources"]["plan"] == PIN)
    base = m.verify()
    counts = p.verify()["counts"]
    check(doc["counts"] == {k: counts[k] for k in ("enrolled", "complete", "eligible")})
    check(doc["rotations"] == base["rotations"] and doc["reads"] == base["reads"])
    check(sum(row["due"] for row in doc["dates"].values()) == counts["enrolled"])
    for day, entry in doc["dates"].items():
        check(day in c.ext.LATER and 0 < entry["due"] <= counts["enrolled"])
        check(entry["quotas"] == [(entry["due"] + i) // 4 for i in range(4)])
    n = base["eligible"]
    check(set(doc["scenarios"]) == set(CASES))
    for case, trials in doc["scenarios"].items():
        check(set(trials) == {"common", "quota"})
        for mode, trial in trials.items():
            arms = trial["arms"]
            check(set(arms) == set(ARMS + (EXTRA if mode == "common" else ())))
            for name, row in arms.items():
                check(all(type(x) is int and x >= 0 for x in row.values()))
                check(0 <= row["timely"] <= row["hit"] <= n)
                check(row["hit"] + row["outside"] <= 16 * counts["complete"])
                check(row["extras"] == 4 * counts["enrolled"])
                check(row["consult"] <= 16 * counts["enrolled"])
                if name not in ("refresh", "cold"):
                    check(
                        row["consult"]
                        == (
                            16 * counts["enrolled"]
                            if name in ("known", "wrong", "repair")
                            else 0
                        )
                    )
                audit_pair(row, row, arms["learn"], n)
                if case in m.CASES and mode == "common" and name in ("memory", "known"):
                    for k in METRICS:
                        check(row[k] == base["scenarios"][case][name][k])
            for name, ref in (("learn", "memory"), ("repair", "wrong")):
                audit_pair(trial[name + "_vs_" + ref], arms[name], arms[ref], n)
            strata = trial["strata"]
            check(set(strata) == set(GROUPS))
            for k, val in doc["counts"].items():
                check(sum(s[k] for s in strata.values()) == val * 16)
            for g, subset in strata.items():
                check(
                    0 <= subset["eligible"] <= subset["complete"] <= subset["enrolled"]
                )
                if case != "mid" and g == "mid":
                    check(subset["enrolled"] == 0)
                for name in ("memory", "learn", "known", "wrong", "repair", "refresh"):
                    arm = subset[name]
                    check(all(type(x) is int and x >= 0 for x in arm.values()))
                    check(arm["timely"] <= subset["eligible"])
                    check(
                        arm["timely"] - subset["learn"]["timely"]
                        == arm["plus"] - arm["minus"]
                    )
                    if g == "same":
                        for k in arm:
                            check(
                                sum(s[name][k] for s in strata.values())
                                == arms[name][k]
                            )
    return doc


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for case, row in doc["scenarios"].items():
        for name, trial in row.items():
            print(
                case,
                name,
                {arm: values["timely"] for arm, values in trial["arms"].items()},
            )
