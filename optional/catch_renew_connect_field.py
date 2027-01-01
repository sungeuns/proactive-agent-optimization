"""Regenerate the TSV, reconstruct jobs, and check each time and cart without a running scheduler."""

import json
from statistics import median

from . import catch_renew_connect_field_live as lab
from . import catch_renew_connect_field_reuse_live as reuse
from . import catch_renew_firstwake_field as cron

agent = lab.agent
need, same = cron.need, cron.same
OUT = lab.ROOT / "results/catch-renew-connect-field.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "1c543c97ce660502241257cb215d7b61d92a03a754547cd7ae46f738830f8b7a"
ALSO = OUT.with_name("catch-renew-connect-field-reuse.json")
EXTRA = RAW.with_name(ALSO.name)
SENSITIVITY = OUT.with_name("catch-renew-connect-field-sensitivity.json")
SECOND = "066884a7302ed27fefc495933c895ff2ed0deffa87693f89973b49d0a90810bd"


def compile_inputs(d, changed, trial):
    base = d["base"]
    initial = trial.tsv(base, False)
    current = trial.tsv(base, changed)
    watch = trial.permissions(base, changed)
    stage = d["run" if changed else "book"]
    need(d["feed"][int(changed)] == lab.sha(current))
    t = next(iter(stage["inputs"].values()))["ms"]
    need(stage["opened"] <= t <= stage["ready"])
    groups = trial.plan(initial, current, watch, t)
    same(
        stage["inputs"],
        {
            k: {
                "ms": t,
                "result": {"action": "schedule", "at_ms": start}
                if start
                else {"action": "cancel"},
            }
            for k, (_, start, keys) in groups.items()
        },
    )
    active = {k: t for k, (_, t, _) in groups.items() if t is not None}
    layouts = {}
    for k, t in active.items():
        policy, _, keys = groups[k]
        for key in keys:
            slots = layouts.setdefault(policy, {})
            need(key not in slots)
            slots[key] = t
    return groups, active, layouts


def reconstruct(d, changed):
    groups, active, layouts = compile_inputs(d, changed, lab)
    # A separate closed form for this synthetic family catches misplaced groups.
    base = d["base"]
    start = (base + 29) * 1000
    for method in ["sku", "second", "bounded", "minimum", "grid3", "grid1"]:
        offset = {
            "sku": lambda j: j,
            "second": lambda j: j,
            "bounded": lambda j: 3 + 4 * (j // 4),
            "minimum": lambda j: 15,
            "grid3": lambda j: 3 + 4 * (j // 4),
            "grid1": lambda j: 1 + 4 * ((j + 2) // 4),
        }[method]
        same(
            layouts[method],
            {
                f"P{i:02}": start + 1000 * offset(i // 4)
                for i in range(64)
                if method != "grid1" or i < 56
            },
        )
    for name in ("refresh", "frozen"):
        times = [22, 26, 14, 18, 19, None, 21, 18, 25, 17]
        if changed:
            times[4] = None
            if name == "refresh":
                times = [22, 14, 26, None, None, 24, None, None, 25, 17]
        same(
            layouts[name],
            {
                f"M{i:02}": (base + slot) * 1000
                for i, slot in enumerate(times)
                if slot is not None
            },
        )
    return groups, active


def assess(base, k, row, w, c, record, trial=lab):
    key, at, result, *quote = record
    need(key == k and c["fired"] <= at <= c["returned"])
    if not agent.active(row, w, at):
        need(record == [k, at, "closed"])
        return result, at, False
    need(len(quote) == 2)
    q, reviewed = quote
    seen = q["seen"]
    need(at <= seen <= reviewed <= c["returned"])
    same(q, trial.quote(base, k, seen))
    if k == "M09":
        w = w | {"enabled": False}
    same(result, agent.review(k, row, w, q, c["fired"], reviewed))
    if result == "candidate":
        need(k != "M09" and q["stock"] and q["total"] == 100000)
        if c["returned"] >= min(row[3] * 1000, w["until"], q["expires"]):
            result = "late"
    return result, reviewed, True


def lifecycle(data, restore=reconstruct):
    base = data["base"]
    book, run, audit = [data[x] for x in ("book", "run", "audit")]
    need(type(base) is int and base * 1000 <= book["opened"])
    need(
        book["stopped"] <= data["issued"] <= run["opened"]
        and run["stopped"] <= audit["opened"]
    )
    pids = set()
    expected = [
        [
            "service-BOs9W1Lz.mjs",
            "e1406ea1b87284633c16104a018d2b9d8cbe4d70d79de409b6ecd265a8d54d95",
        ],
        [
            "gateway-scheduler-BlHe-vxP.mjs",
            "f24723a3c30eff07d4e75f14e698ac6dbf8181f4c37c7628b1817b20657aa7b4",
        ],
    ]
    for stage in (book, run, audit):
        same(stage["refs"], expected)
        for pid in (stage["pid"], stage["child"]):
            need(type(pid) is int and pid > 0 and pid not in pids)
            pids.add(pid)
    _, initial = restore(data, False)
    jobs, active = restore(data, True)
    cron.lifecycle(book, "book", {}, initial)
    calls = cron.lifecycle(run, "run", initial, active)
    cron.lifecycle(audit, "audit", {}, {})
    need(all(c["child"] == run["child"] for c in calls.values()))
    stats = {
        "openclaw": run["openclaw"],
        "node": run["node"],
        "restored": len(initial),
        "calls": len(calls),
        "auditPending": len(audit["pending"]),
        "removed": len(set(initial) - set(active)),
        "added": len(set(active) - set(initial)),
        "moved": sum(initial[k] != active[k] for k in initial.keys() & active.keys()),
    }
    return stats, jobs, calls


def verify(data):
    same(data["sources"], lab.sources())
    result, jobs, calls = lifecycle(data)
    base = data["base"]
    table = agent.connect.feed(lab.tsv(base, True))
    watches = lab.permissions(base, True)
    for mode in lab.TREATMENTS:
        bulk = mode not in ("refresh", "frozen")
        domain = lab.BULK if bulk else lab.EDIT
        eligible = (
            {k for k in lab.BULK if int(k[1:]) % 4 < 3}
            if bulk
            else {"M00", "M01", "M02", "M05"}
        )
        outcomes = dict.fromkeys(domain, "notScheduled")
        delays = []
        speed = []
        reads = 0
        for job, c in calls.items():
            method, _, keys = jobs[job]
            if method != mode:
                continue
            last = c["fired"]
            delays.append(c["returned"] - c["due"])
            for key, record in zip(keys, c["rows"], strict=True):
                need(last <= record[1])
                outcome, last, queried = assess(
                    base, key, table[key], watches[key], c, record
                )
                need(outcomes[key] == "notScheduled")
                outcomes[key] = outcome
                reads += queried
                if outcome == "candidate":
                    need(key in eligible)
                    delay = c["returned"] - table[key][2] * 1000
                    need(
                        delay >= 0
                        and (not bulk or int(key[1:]) % 4 != 2 or delay < 4000)
                    )
                    speed.append(delay)
        result[mode] = {
            "jobs": len(delays),
            "cartReads": reads,
            "eligible": len(eligible),
            "hits": len(speed),
            "withinOneSecond": sum(v < 1000 for v in speed),
            "wrong": sum(outcomes[k] == "candidate" for k in set(domain) - eligible),
            "missed": sorted(k for k in eligible if outcomes[k] != "candidate"),
            "fromStartMs": {"median": median(speed), "max": max(speed)},
            "processingMs": {"median": median(delays), "max": max(delays)},
            "outcomes": outcomes
            if not bulk
            else {
                k: sum(o == k for o in outcomes.values())
                for k in sorted(set(outcomes.values()))
            },
        }
    return result


def restore_group(d, changed):
    groups, active, layouts = compile_inputs(d, changed, reuse)
    for mode in reuse.TREATMENTS:
        expected = {}
        for i in range(48):
            second = 15 + i // 2
            if changed and i < 2:
                second = 39
            elif changed and i % 2 == 0 and mode != "stale":
                second = second + 1 if second < 38 else 16
            expected[f"R{i:02}"] = (d["base"] + second) * 1000
        same(layouts[mode], expected)
    return groups, active


def verify_reuse(d):
    same(d["sources"], reuse.sources())
    result, jobs, calls = lifecycle(d, restore_group)
    base = d["base"]
    table = agent.connect.feed(reuse.tsv(base, True))
    watches = reuse.permissions(base, True)
    run = d["run"]
    for mode in reuse.TREATMENTS:
        edits = [
            action
            for key, action, _, t in run["events"]
            if t <= run["ready"] and jobs[key][0] == mode
        ]
        outcomes = {}
        reads = 0
        returned = []
        for key, c in calls.items():
            method, _, items = jobs[key]
            if method != mode:
                continue
            last = c["fired"]
            returned.append(c["returned"] - c["due"])
            for k, record in zip(items, c["rows"], strict=True):
                need(k not in outcomes and last <= record[1])
                outcomes[k], last, queried = assess(
                    base, k, table[k], watches[k], c, record, reuse
                )
                reads += queried
                if outcomes[k] == "candidate":
                    need(0 <= c["returned"] - table[k][2] * 1000 < 3000)
        same(sorted(outcomes), reuse.ITEMS)
        missed = sorted(k for k, value in outcomes.items() if value != "candidate")
        result[mode] = {
            "jobs": len(returned),
            "removed": edits.count("removed"),
            "added": edits.count("added"),
            "edits": len(edits),
            "cartReads": reads,
            "hits": len(outcomes) - len(missed),
            "missed": missed,
            "eligible": len(reuse.ITEMS),
            "maxMs": max(returned),
        }
    return result


def sensitivity(d):
    """Post-hoc only. Shorter stock or a later handoff can only discard observed candidates."""
    measured = verify(d)
    jobs, _ = reconstruct(d, True)
    base = d["base"]
    rows = agent.connect.feed(lab.tsv(base, True))
    watches = lab.permissions(base, True)
    delays = [0, 500, 1000, 1500, 2000]
    horizons = [1000, 2000, 3000, 4000]
    cells = {}
    for mode in lab.TREATMENTS[:6]:
        matrix = []
        for stock in horizons:
            remaining = []
            for c in d["run"]["calls"]:
                if jobs[c["id"]][0] != mode:
                    continue
                for key, _, decision, q, _ in c["rows"]:
                    if decision != "candidate":
                        continue
                    _, _, start, end, _, _ = rows[key]
                    deadline = min(end * 1000, watches[key]["until"], q["expires"])
                    if int(key[1:]) % 4 == 2:
                        deadline = min(deadline, start * 1000 + stock)
                    remaining.append(deadline - c["returned"])
            matrix.append(
                [sum(margin > delay for margin in remaining) for delay in delays]
            )
        need(matrix[-1][0] == measured[mode]["hits"])
        cells[mode] = matrix
    return {
        "method": "postHocDeadlineReplay",
        "rowsStockMs": horizons,
        "columnsExtraHandoffMs": delays,
        "eligible": 48,
        "hits": cells,
    }


def frozen(path=RAW, pin=PIN):
    raw = path.read_bytes()
    need(lab.sha(raw) == pin)
    return json.loads(raw, object_pairs_hook=agent.connect.unique)


def check():
    result = verify(frozen())
    same(result, json.loads(OUT.read_bytes(), object_pairs_hook=agent.connect.unique))
    repeated = verify_reuse(frozen(EXTRA, SECOND))
    same(
        repeated, json.loads(ALSO.read_bytes(), object_pairs_hook=agent.connect.unique)
    )
    result["reuse"] = repeated
    analysis = sensitivity(frozen())
    same(
        analysis,
        json.loads(SENSITIVITY.read_bytes(), object_pairs_hook=agent.connect.unique),
    )
    result["sensitivity"] = analysis
    return result


if __name__ == "__main__":
    data = check()
    print(
        json.dumps(
            {
                k: [data[k]["jobs"], data[k]["hits"], data[k]["eligible"]]
                for k in lab.TREATMENTS
            }
            | {
                "editsAndHits": {
                    k: [data["reuse"][k]["edits"], data["reuse"][k]["hits"]]
                    for k in reuse.TREATMENTS
                }
            }
        )
    )
