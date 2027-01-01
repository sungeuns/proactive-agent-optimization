"""Independent dispatch audit and an offline replay of actual quote durations."""

import argparse
import json
from itertools import product
from pathlib import Path
from random import Random
from statistics import median

from . import catch_renew_crossing_woo as wc
from .catch_renew_crossing_woo import ROOT, check, digest, same

PLAN = ROOT / "research/catch-renew-burst-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-burst.json"
LAG = OUT.with_name("catch-renew-burst-lag.json")
LAG_PIN = "ca0f79ed307093acec028655b7d544fe01984a63f3e0fb47aef5d3bb20d2e37d"
PIN = "793db41feb5448bd40f3004ed0b70bf47144415d2273b75c347ab3fa5c4796a7"
PINS = {
    ROOT
    / "optional/catch_renew_burst_lag_live.py": "b9d3d42fb2907d1b67ef3fff7a7dc7f9fb269adaf3ed202ad93d20779356aff7",
    ROOT
    / "optional/catch_renew_burst_lag_run.sh": "5beab2fd9bd624e737b3d9a7af97faa18b8fd5140accfe1f28c8f884c4b6baa7",
    ROOT
    / "research/catch-renew-burst-lag-plan.ko.md": "c9b676fec00516a8ca75bb170c600c92c3dbfac9fc2ca4a252023e4bc94c9e0b",
    ROOT
    / "research/catch-renew-burst-delay-plan.ko.md": "8299c342028460dbc0be43f394e8864a63e782e05f5bd135059e98313dfe089d",
    PLAN: "ba74063ccdfac35e069dd870db23a5945d54df1bb8af26e990b4ca3619744d48",
    ROOT
    / "optional/catch_renew_burst_live.py": "64cf056f927c477183568db7486c299c76eeb2bd9ca45113f5e42e843f2e128d",
    ROOT
    / "optional/catch_renew_burst_run.sh": "4013380a7edabb9578f923a5ae4034fc9aeeb8700557edb977b4e4816af88fdc",
    ROOT
    / "optional/catch_renew_shelfstart_woo_live.py": "1b31ecfc4eb74aedfa4ef8efb0eb8723f786bcc30a80144e62e976d63e5c9103",
    ROOT
    / "optional/catch_renew_shelfstart_woo.php": "7744ff1b821b38e90816f567069531d90fcae6b2e3d24785b19896b33b81897b",
    ROOT
    / "optional/woo/bootstrap.php": "eb4f069eff59f13156286da29f6911f8f727d8ac92c7a3b5dd91122f9755073a",
    ROOT
    / "optional/woo/patch.php": "4d532843fbf3385ae7269f1042e90312ed60a79668e256b4432e523629b34898",
    ROOT
    / "optional/woo/quote_http.py": "25036cb678a33d676cd4db36505b57fb0ea9a0db6841ec04d4f548266b06100b",
    ROOT
    / "optional/woo/runtime.py": "42516db69d23da83839241bdc8bf87dd118f81436f5ac649769f1cc2c3cbb18c",
    ROOT
    / "optional/woo/turns_batch.php": "383575a1aa900b7caf0bf16d971d0491b73873088c60d27df2d46602cd84babc",
}
MS = 1_000_000
GROUPS = ("back", "front", "mixed", "stock")
POLICIES = ("fifo", "fit", "edf", "wrong")
DELAYED = ("fifo", "edf", "adaptive")
DUE = {
    "back": (1350, 1370, 1390, 1410, 1430, 1450, 280, 340, 400, 460, 520, 580),
    "front": (280, 340, 400, 460, 520, 580, 1350, 1370, 1390, 1410, 1430, 1450),
    "mixed": (1350, 580, 1370, 520, 1390, 460, 1410, 400, 1430, 340, 1450, 280),
    "stock": (
        220,
        260,
        300,
        340,
        1410,
        1430,
        1450,
        1470,
        1490,
        1510,
        340,
        400,
        460,
        520,
        580,
        640,
    ),
}


def specs(scene, rep):
    all_pairs = list(product(wc.SHIPPING, wc.SKU))
    if rep:
        all_pairs.reverse()
    yes, no = [], []
    for z, k in all_pairs:
        (yes if wc.bill(z, k)["status"] == 201 else no).append((z, k))
    pairs = (no + yes) if scene == "stock" else yes
    return [
        (i * 15 * MS, deadline * MS, z, k)
        for i, (deadline, (z, k)) in enumerate(zip(DUE[scene], pairs, strict=True))
    ]


def hints(jobs, arm):
    if arm == "fifo":
        return [None] * len(jobs)
    times = [d for _, d, _, _ in jobs]
    if arm == "wrong":
        times.reverse()
    return times


def choose(pending, arrivals, now, announced, arm, guard=45 * MS):
    # Only arrivals up to this instant participate in a policy's choice.
    waiting = sorted(i for i in pending if arrivals[i] <= now)
    possible = [i for i in waiting if arm == "fifo" or announced[i] - now > guard]
    if possible:
        return (
            possible[0]
            if arm in ("fifo", "fit")
            else min(possible, key=lambda i: announced[i])
        ), False
    if len(waiting) == len(pending):
        return waiting[0], True
    return None, False


def replay(jobs, durations, arm):
    announced = hints(jobs, arm)
    arrivals = [j[0] for j in jobs]
    todo = set(range(len(jobs)))
    t = 0
    wins = []
    past = []
    while todo:
        guard = median(past) if arm == "adaptive" and past else 45 * MS
        i, _ = choose(todo, arrivals, t, announced, arm, guard)
        if i is None:
            t = min(arrivals[k] for k in todo if arrivals[k] > t)
            continue
        todo.remove(i)
        t += durations[i]
        past.append(durations[i])
        if t < jobs[i][1] and wc.bill(*jobs[i][2:])["status"] == 201:
            wins.append(i)
    return wins


def ceiling(jobs, durations):
    """Store only the earliest finish for each reachable subset of good items."""
    slots = [i for i, (_, _, z, k) in enumerate(jobs) if wc.bill(z, k)["status"] == 201]
    times = [None] * (1 << len(slots))
    times[0] = 0
    high = 0
    for mask, finish in enumerate(times):
        if finish is None:
            continue
        high = max(high, mask.bit_count())
        for j, i in enumerate(slots):
            nxt = mask | (1 << j)
            if nxt == mask:
                continue
            end = max(finish, jobs[i][0]) + durations[i]
            if end < jobs[i][1] and (times[nxt] is None or end < times[nxt]):
                times[nxt] = end
    return high


def verify_wave(wave, scene, rep, arm, metrics, lag):
    same([wave["scene"], wave["arm"]], [scene, arm], "unexpected order")
    jobs = specs(scene, rep)
    announced = hints(jobs, arm)
    arrivals = []
    for req, (released, _, zone, sku), hint in zip(
        wave["requests"], jobs, announced, strict=True
    ):
        t = req["at"]
        same(
            req,
            {"zone": zone, "sku": sku, "at": t, "hint": hint},
            "request scope or metadata",
        )
        check(
            type(t) is int and released <= t and (not arrivals or t > arrivals[-1]),
            "arrival",
        )
        arrivals.append(t)
    n = len(jobs)
    check(len(wave["work"]) == n and type(wave["wall"]) is int, "worker count")
    todo = set(range(n))
    costs = [0] * n
    responses = []
    wins = []
    last = 0
    held = out = diagnosed = late_start = diagnostic_wins = 0
    past = []
    for work in wave["work"]:
        i, decision, start, end = [work[k] for k in ("index", "select", "begin", "end")]
        check(all(type(x) is int for x in (i, decision, start, end)), "timing type")
        check(last <= decision <= start < end <= wave["wall"], "serial worker")
        guard = median(past) if arm == "adaptive" and past else 45 * MS
        expected, diag = choose(todo, arrivals, decision, announced, arm, guard)
        check(i == expected and diag is work["diagnostic"], "unexpected dispatch")
        todo.remove(i)
        _, deadline, z, k = jobs[i]
        evidence = wc.audit_row(work["row"], z, k, lag, "one", metrics)
        past.append(evidence["elapsed"])
        check(
            evidence["elapsed"] <= end - start and evidence["callbacks"] == 3,
            "cart timing",
        )
        costs[i] = end - start
        bill = work["row"]["bill"]
        diagnosed += int(diag)
        late_start += int(start >= deadline)
        if bill["status"] == 201:
            check(bill["total"] <= 100002, "over cap")
            responses.append(end - arrivals[i])
            if end < deadline:
                wins.append(i)
                diagnostic_wins += int(diag)
        else:
            held += int(bill["error"] == wc.HELD)
            out += int(bill["error"] == wc.OUT)
        last = end
    delay = max(t - job[0] for t, job in zip(arrivals, jobs, strict=True))
    return {
        "wins": sorted(wins),
        "held": held,
        "out": out,
        "diagnostics": diagnosed,
        "diagnostic_wins": diagnostic_wins,
        "late_start": late_start,
        "duration": costs,
        "responses": responses,
        "max_release_error": delay,
    }


def audit(doc, lag=0):
    check(len(doc) == 2, "two independent stores")
    order = list(product(GROUPS, DELAYED if lag else POLICIES))
    last = 0
    result = []
    for rep, store in enumerate(doc):
        wc.validate_install(store)
        published = store["public"]["at"]
        after = store["after"]["at"]
        check(last < store["change"]["at"] <= published < after, "store order")
        last = after
        same(store["after"], store["public"] | {"at": after}, "changed store")
        rows = {}
        source = iter(store["metrics"])
        for wave, (name, arm) in zip(
            store["waves"], order[:: -1 if rep else 1], strict=True
        ):
            rows.setdefault(name, {})[arm] = verify_wave(
                wave, name, rep, arm, source, lag
            )
        check(not list(source), "unused server metrics")
        check(
            sum(w["wall"] for w in store["waves"]) <= (after - published + 1) * MS,
            "wall time",
        )
        result.append(rows)
    return result


def delay(rows):
    result = {}
    for ms in (0, 10, 30, 60):
        regular = [0] * 4
        mixed = [0] * 3
        for rep, g in enumerate(rows):
            for number, name in enumerate(GROUPS):
                jobs = specs(name, rep)
                costs = [ns + ms * MS for ns in g[name]["fifo"]["duration"]]
                regular[3] += ceiling(jobs, costs)
                for j in range(33):
                    temp = jobs
                    if j:
                        deadlines = [t for _, t, _, _ in jobs]
                        Random(2860000 + rep * 10000 + number * 100 + j).shuffle(
                            deadlines
                        )
                        temp = [
                            (s, deadlines[i], z, k)
                            for i, (s, _, z, k) in enumerate(jobs)
                        ]
                    counts = mixed if j else regular
                    for i, arm in enumerate(("fifo", "edf", "adaptive")):
                        counts[i] += len(replay(temp, costs, arm))
        check(max(regular[:3]) <= regular[3], "clairvoyant bound")
        result[str(ms)] = {"regular": regular, "shuffled": mixed}
    return result


def paired(rows, arm):
    extra = lost = urgent = patient = diagnostics = late = 0
    responses = []
    for g in rows:
        for name, r in g.items():
            baseline = set(r["fifo"]["wins"])
            wins = set(r[arm]["wins"])
            extra += len(wins - baseline)
            lost += len(baseline - wins)
            urgent += sum(DUE[name][i] < 1000 for i in wins)
            patient += sum(DUE[name][i] >= 1000 for i in wins)
            diagnostics += r[arm]["diagnostics"]
            late += r[arm]["late_start"]
            responses.extend(r[arm]["responses"])
    check(len(responses) == 96, "eligible sample size")
    return {
        "gain": extra,
        "loss": lost,
        "urgent": urgent,
        "patient": patient,
        "diagnostics": diagnostics,
        "late_start": late,
        "p95_ms": round(sorted(responses)[91] / MS, 2),
    }


def report(rows, lag=0):
    arms = DELAYED if lag else POLICIES
    actual = {}
    fixed = {}
    durations = []
    max_delay = 0
    for rep, g in enumerate(rows):
        for name in GROUPS:
            r = g[name]
            key = f"{rep}/{name}"
            jobs = specs(name, rep)
            p = r["fifo"]["duration"]
            top = ceiling(jobs, p)
            actual[key] = [len(r[arm]["wins"]) for arm in arms]
            fixed[key] = [len(replay(jobs, p, arm)) for arm in arms]
            check(
                all(v <= top for v in fixed[key]),
                "fixed service bound",
            )
            fixed[key].append(top)
            for arm in arms:
                durations.extend(r[arm]["duration"])
                max_delay = max(max_delay, r[arm]["max_release_error"])
    return {
        "calls": len(durations),
        "service_ms": [
            round(x / MS, 3)
            for x in (min(durations), median(durations), max(durations))
        ],
        "max_arrival_lag_ms": round(max_delay / MS, 3),
        "actual": actual,
        "paired": {k: paired(rows, k) for k in arms},
        "fixed": fixed,
        "delay": delay(rows) if not lag else None,
    }


def read(lag=0):
    for path, pin in (wc.PINS | PINS | {OUT: PIN, LAG: LAG_PIN}).items():
        check(digest(path.read_bytes()) == pin, "record or source changed")
    return json.loads((LAG if lag else OUT).read_bytes())


def verified():
    return {str(lag): report(audit(read(lag), lag), lag) for lag in (0, 60)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    parser.add_argument("--lag", type=int, choices=(0, 60), default=0)
    args = parser.parse_args()
    print(
        json.dumps(
            report(audit(json.loads(args.fresh.read_bytes()), args.lag), args.lag)
            if args.fresh
            else verified(),
            indent=2,
        )
    )
