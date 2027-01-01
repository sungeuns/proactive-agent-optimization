"""Replay the anonymous scheduler logs without OpenClaw, network or real timers."""

import json
import statistics
import sys
from collections import Counter

from . import catch_renew_firstwake_field_burst as burst
from . import catch_renew_firstwake_field_group as grouped
from . import catch_renew_firstwake_field_live as lab

wake = lab.wake
app = wake.app
OUT = lab.ROOT / "results/catch-renew-firstwake-field.json"
RAW = OUT.parent / "measured" / OUT.name
BURST = RAW.with_name("catch-renew-firstwake-field-burst.json")
PIN = "01b1255e69488b1fec45f187c508d90a138c1a7c42e31660e8fba30c0f38ec26"
BURST_PIN = "d80aed3e245014a23c739b7e70fe66e2718684f37e0360bf84b8bcf7d98627a1"


def need(test):
    if not test:
        raise ValueError("Inconsistent FirstWake trace")


def same(a, b):
    need(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def signed(path, pin):
    raw = path.read_bytes()
    need(lab.sha(raw) == pin)
    return json.loads(raw, object_pairs_hook=app.terms.unique)


def lifecycle(stage, name, restored, armed):
    """Reconcile persisted jobs, calls and the actual scheduler events."""
    need(stage["node"] == "24.19.0" and stage["openclaw"] == "2026.12.12")
    need(
        stage["stage"] == name and stage["opened"] <= stage["ready"] <= stage["stopped"]
    )
    same(stage["restored"], restored)
    same(stage["armed"], armed)
    same(stage["pending"], armed if name == "book" else {})
    need(not armed or stage["ready"] < min(armed.values()))
    calls = {row["id"]: row for row in stage["calls"]}
    need(len(calls) == len(stage["calls"]))
    need(set(calls) == (set(armed) if name == "run" else set()))
    expected = Counter()
    for key, old in restored.items():
        if armed.get(key) != old:
            expected[key, "removed", None, "setup"] += 1
    for key, new in armed.items():
        if restored.get(key) != new:
            expected[key, "added", None, "setup"] += 1
    for key, c in calls.items():
        need(
            c["due"] == armed[key]
            and c["due"] <= c["fired"] <= c["returned"] <= stage["stopped"]
        )
        for action, status in (
            ("started", None),
            ("finished", "ok"),
            ("removed", None),
        ):
            expected[key, action, status, "run"] += 1
    actual = Counter()
    last = stage["opened"]
    for key, action, status, ms in stage["events"]:
        need(last <= ms <= stage["stopped"])
        last = ms
        period = "setup" if ms <= stage["ready"] else "run"
        if period == "run":
            c = calls[key]
            need(
                c["due"] <= ms <= c["fired"]
                if action == "started"
                else c["returned"] <= ms
            )
        actual[key, action, status, period] += 1
    need(expected == actual)
    return calls


def derive(base, key, revised):
    case = lab.cases()[key]
    data = lab.publish(base, case, revised)
    if revised:
        prior = lab.publish(base, case, False)
        data["previous"] = app.read(prior["calendar"], prior["kind"])
    return data


def schedules(base, stage, revised):
    need(set(stage["inputs"]) == set(lab.cases()))
    armed = {}
    for key, entry in stage["inputs"].items():
        data = derive(base, key, revised)
        now = entry["ms"]
        need(stage["opened"] <= now <= stage["ready"])
        result = wake.decide("next", data | {"now_ms": now})
        same(
            entry,
            {
                "ms": now,
                "calendar": lab.sha(data["calendar"].encode()),
                "result": result,
            },
        )
        if result["action"] == "schedule":
            armed[key] = result["at_ms"]
    return armed


def assess(base, key, c):
    data = derive(base, key, True)
    name = lab.cases()[key][0]
    seen = c["quote"]["observed_ms"]
    need(c["fired"] <= c["ms"] <= seen <= c["reviewed"] <= c["returned"])
    same(c["result"], wake.decide("next", data | {"now_ms": c["ms"]}))
    need(c["result"]["action"] == "check")
    quote = lab.current_cart(base, name, seen)
    same(quote, c["quote"])
    if name == "during":
        data["watch"]["enabled"] = False
    if name == "late":
        need(c["reviewed"] >= quote["expires_ms"])
    result = wake.decide(
        "review",
        data | {"fired_ms": c["fired"], "quote": quote, "now_ms": c["reviewed"]},
    )
    same(result, c["decision"])
    if result["action"] != "candidate":
        return result["reason"]
    opens = (base + lab.SLOTS[name][1]) * 1000
    need(
        name in ("steady", "earlier", "later")
        and opens <= seen <= c["returned"] < min(opens + 4000, result["before_ms"])
    )
    need(quote["stock"] and quote["total"] == result["total"] <= 100000)
    return "candidate"


def verify(data):
    same(data["sources"], lab.sources())
    base = data["base"]
    book, run, audit = [data[phase] for phase in ("book", "run", "audit")]
    need(len({entry["pid"] for entry in (book, run, audit)}) == 3)
    need(
        base * 1000 <= book["opened"]
        and book["stopped"] <= data["issued"] <= run["opened"]
    )
    need(data["issued"] >= (base + 1) * 1000 and run["stopped"] <= audit["opened"])
    first = schedules(base, book, False)
    revised = schedules(base, run, True)
    lifecycle(book, "book", {}, first)
    calls = lifecycle(run, "run", first, revised)
    lifecycle(audit, "audit", {}, {})
    by_kind = {"html": {}, "json": {}}
    for key, (name, policy, kind) in lab.cases().items():
        outcome = assess(base, key, calls[key]) if key in calls else "disarmed"
        by_kind[kind][f"{policy}/{name}"] = outcome
    rows = {}
    for kind, d in by_kind.items():
        rows[kind] = {
            "eligible": 3,
            "hits": sum(
                d["refresh/" + n] == "candidate" for n in ("steady", "earlier", "later")
            ),
            "movedEligible": 2,
            "movedHits": {
                p: sum(d[p + "/" + n] == "candidate" for n in ("earlier", "later"))
                for p in ("refresh", "frozen")
            },
            "negativeControls": 6,
            "wrong": sum(
                d["refresh/" + n] == "candidate"
                for n in ("cancel", "revoke", "over", "stock", "late", "during")
            ),
            "outcomes": d,
        }
    starts = [c["fired"] - c["due"] for c in calls.values()]
    ends = [c["returned"] - c["due"] for c in calls.values()]
    return {
        "openclaw": run["openclaw"],
        "node": run["node"],
        "restored": len(first),
        "moved": sum(first[k] != v for k, v in revised.items()),
        "disarmed": len(first) - len(revised),
        "calls": len(calls),
        "duplicates": len(run["calls"]) - len(calls),
        "auditPending": len(audit["restored"]),
        "cartReads": len(calls),
        "withoutReviewWouldPass": sum(
            c["result"]["action"] == "check" for c in calls.values()
        ),
        "candidates": sum(
            c["decision"]["action"] == "candidate" for c in calls.values()
        ),
        "startMs": {
            "min": min(starts),
            "median": statistics.median(starts),
            "max": max(starts),
        },
        "returnMs": {
            "min": min(ends),
            "median": statistics.median(ends),
            "max": max(ends),
        },
        "formats": rows,
    }


def burst_rows(group, c, stop):
    need(len(c["rows"]) == len(group))
    count = Counter()
    inputs, outputs = [], []
    last = c["fired"]
    for d, row in zip(group, c["rows"], strict=True):
        ms = row[0]
        need(last <= ms <= c["returned"])
        check = wake.decide("next", d | {"now_ms": ms})
        last = ms
        if check["action"] != "check":
            need(len(row) == 1)
            continue
        count["cartReads"] += 1
        _, seen, reviewed, result = row
        need(ms <= seen <= reviewed <= c["returned"])
        last = reviewed
        sku = d["watch"]["sku"]
        q = burst.quote(sku, seen)
        inputs.append(d | {"fired_ms": c["fired"], "quote": q, "now_ms": c["returned"]})
        outputs.append(result["action"])
        same(
            result,
            wake.decide(
                "review", d | {"fired_ms": c["fired"], "quote": q, "now_ms": reviewed}
            ),
        )
        if result["action"] == "candidate":
            if c["returned"] >= min(stop, result["before_ms"]):
                count["expiredBeforeReturn"] += 1
            elif int(sku[-2:]) % 8 >= 6 or result["total"] != 100000:
                count["wrong"] += 1
            else:
                count["hits"] += 1
    if inputs and not count["expiredBeforeReturn"]:
        # Cross-check the portable wrapper after measurement. Validate again
        # at the actual return time of the whole callback.
        same([d["action"] for d in grouped.decide("review", inputs)], outputs)
    return count


def verify_burst(data):
    same(data["sources"], burst.sources())
    stage = data["run"]
    armed = {}
    groups = []
    for i, width in enumerate(burst.SIZES):
        group = {}
        for chunk in burst.chunks(burst.fixture(data["base"], i), width):
            key = f"batch-{len(armed):03}"
            entry = stage["inputs"][key]
            ms = entry["ms"]
            need(stage["opened"] <= ms <= stage["ready"])
            for item in chunk:
                same(entry["result"], wake.decide("next", item | {"now_ms": ms}))
            group[key] = chunk
            armed[key] = entry["result"]["at_ms"]
            same(
                grouped.decide("next", [item | {"now_ms": ms} for item in chunk]),
                {
                    "groups": [{"at_ms": armed[key], "indexes": list(range(width))}],
                    "check": [],
                    "hold": [],
                },
            )
        need(len({armed[k] for k in group}) == 1)
        groups.append(group)
    need(set(stage["inputs"]) == set(armed))
    calls = lifecycle(stage, "run", {}, armed)
    rounds = []
    for width, group in zip(burst.SIZES, groups, strict=True):
        totals = Counter(hits=0, wrong=0, expiredBeforeReturn=0, cartReads=0)
        for key, chunk in group.items():
            totals.update(burst_rows(chunk, calls[key], armed[key] + 1000))
        rounds.append(
            {
                "group": width,
                "eligible": 48,
                "jobs": len(group),
                **totals,
                "lastReturnMs": max(calls[k]["returned"] - armed[k] for k in group),
            }
        )
    return {"calls": len(calls), "items": len(groups) * burst.ITEMS, "rounds": rounds}


def replay():
    return {
        "pin": PIN,
        "burstPin": BURST_PIN,
        "measured": verify(signed(RAW, PIN)),
        "burst": verify_burst(signed(BURST, BURST_PIN)),
    }


def check():
    data = replay()
    same(lab.load(OUT), data)
    return data


def main():
    need(sys.argv[1:] in ([], ["--demo"]))
    result = check()
    m = result["measured"]
    if len(sys.argv) == 1:
        print(json.dumps(result, ensure_ascii=False))
        return
    print(
        f"OpenClaw 예약 {m['restored']}건 복구, {m['moved']}건 이동, {m['disarmed']}건 취소"
    )
    print(f"합성 카트 {m['cartReads']}건 확인, 검토 후보 {m['candidates']}건")
    for r in result["burst"]["rounds"]:
        print(
            f"{r['group']}개씩 묶음 · 1초 안에 {r['hits']}/{r['eligible']}건 · 마지막 반환 {r['lastReturnMs']}ms"
        )


if __name__ == "__main__":
    main()
