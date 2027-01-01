"""Audit the local OpenClaw reads and two SDK subscriptions without launching them."""

import hashlib
import json

from tools.offerwatch_renew_roster import need, rpc

from .catch_renew_roster_app import ROOT, package

PINS = {
    "retry-guard": "a271182b52e54dfc0aa422f4aeb1c751d0147a5ca71c1c08c7486aae6b7ed101",
    "wake-guard": "296d845f502c28be27e41abccebf2d34596d330bb8b2998f35c92fcbfe3b6dbb",
    "host-guard": "075473ec3580b5225a179d52f240b8dcea437bcfb0fabadc48654565834b79d7",
    "sdk-guard": "64fa56ba4dd749a1e3ea0b90b609e2873f73cbe383f5b13ca8b3d27dfd32aced",
    "host": "2a1052b1ad2cbfed8d1956bfdafcb176f6ba4fdc6fd7a66d0ede1f27cb5e6af1",
    "sdk": "9f6163b006a507746dd7f157e66c7980a51b133bad4fded00e3728129848e14d",
    "wake": "64747cfdbcbd6b5ee8d13de94464ca3cacb581af8b5a67f6d9f22f0319593696",
    "retry": "0c03c0b4578767b9a5c26e4dcd43129b1d546dfa0bc7ad31a797d10783513a45",
}
ENTRY = "0d2bff2ec0e414d52df18854afed746f90259bf6b53c48292b773d2711cba41a"
EXAMPLES = ROOT / "examples/renew-roster"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(name):
    data = (ROOT / "results/measured" / f"catch-renew-roster-{name}.json").read_bytes()
    need(sha(data) == PINS[name])
    return json.loads(data, object_pairs_hook=rpc.board.unique)


def check_host(d, app=package):
    need(
        d["app"] == sha(app()) and d["entry"] == ENTRY and d["openclaw"] == "2026.12.12"
    )
    need(d["sdk"] == "2.4.0" and 0 < d["elapsed"] < 25000)
    need(
        d["byteCounts"]
        == {
            "history": [60076, 60076, 240076],
            "current": [60076] * 3,
            "observed": [60076] * 4,
        }
    )
    for stage, expected in (
        ("first", {"current": [0], "history": [0], "observed": [0, 3, 5, 6]}),
        (
            "resume",
            {"current": [0, 1, 2], "history": [0, 1, 2, 3], "observed": [0, 1, 2, 3]},
        ),
    ):
        need(d[stage].keys() == expected.keys())
        for name, kinds in expected.items():
            case = d[stage][name]
            ids = [f"R{i:04d}" for i in range(80) if i % 10 in kinds]
            methods = [
                "initialize",
                "notifications/initialized",
                "tools/list",
                "resources/list",
                "resources/read",
            ]
            need(
                case["ids"] == ids
                and case["status"] == "check"
                and case["bytes"] == 28 + 66 * len(ids)
            )
            if stage == "resume":
                methods.append("resources/read")
                need(case["after"] == ids[1:] and case["idleReads"] == 0)
            need(case["methods"] == methods)
    return {a: len(x["ids"]) for a, x in d["resume"].items()}


def check_sdk(d):
    need(d["sdk"] == "2.6.0" and [q["mode"] for q in d["tests"]] == ["mixed", "dense"])
    stats = {}
    for test in d["tests"]:
        mixed = test["mode"] == "mixed"
        n = 48 if mixed else 24
        need(0 < test["elapsed"] < 27000 and len(test["arms"]) == 6)
        sizes = [15436 + int(not mixed and i >= 9) for i in range(n + 1)]
        need(test["bytes"] == sizes)
        result = stats[test["mode"]] = {}
        for a in test["arms"]:
            v, k = a["version"], a["kind"]
            need(v in (rpc.LEGACY, rpc.CURRENT) and k in ("all", "tracked", "checks"))
            need(a["processes"] == 1 + (v == rpc.CURRENT))
            need(k not in result.setdefault(v, {}))
            start = 1 if not mixed or k == "all" else (25 if k == "tracked" else 48)
            events = list(range(start, n + 1))
            seen = [0, *events, n + 1]
            need(a["events"] == events and [r[0] for r in a["reads"]] == seen)
            expected = []
            for i in range(1, n + 1):
                ok = i == 48 if mixed else i % 2 == 1
                rev = 2 if mixed else i + 1
                expected.append([["A0001", rev, 100000]] if ok else [])
            need(a["held"] == expected)
            for i, b in a["reads"]:
                at = min(i, n)
                ok = bool(at and expected[at - 1])
                width = int(not mixed and at >= 9)
                if k == "checks":
                    need(b == (94 + width if ok else 29))
                else:
                    need(b == (14337 if k == "all" else 897) + width)
            need(len(a["parses"]) >= n + 1)
            for b, ns, pid in a["parses"]:
                need(b in sizes and ns > 0 and 0 <= pid < a["processes"])
            result[v][k] = {
                "events": len(events),
                "calls": len(seen),
                "bytes": sum(b for _, b in a["reads"]),
                "opens": len(a["parses"]),
                "input": sum(b for b, _, _ in a["parses"]),
                "ms": round(sum(ns for _, ns, _ in a["parses"]) / 1e6),
            }
    return stats


def timed(d, retry, app=package):
    guard = app != package
    need(
        d["app"] == sha(app()) and d["openclaw"] == "2026.12.12" and d["entry"] == ENTRY
    )
    for script in ["relay", "watch"] if retry else ["watch"]:
        need(d[script] == sha((EXAMPLES / f"{script}.py").read_bytes()))
    need([t["rep"] for t in d["tests"]] == [0, 1])
    totals = {}
    for t in d["tests"]:
        base, rep = t["base"], t["rep"]
        order = {
            i: (at + rep * 250, width)
            for i, (at, width) in enumerate(
                zip([220, 1060, 1920, 2690, 3810, 4590], [400, 410, 460, 480, 510, 480])
            )
        }
        order.update({i + 20: (70 + 465 * i, 3000) for i in range(12)})
        order.update({6: (650, 3000), 7: (3350, 3000)})
        need(t["initial"] == 15180 and len(t["edits"]) == 20)
        expected = {}
        sizes = [t["initial"]]
        for tick, i, started, done, end, size in t["edits"]:
            need(order.pop(i) == (tick, end - started - 1000))
            need(
                base + tick <= started <= done < end - 1000 and size == sizes[-1] + 118
            )
            sizes.append(size)
            if i < 6:
                expected[f"P{i:03d}"] = (done, end)
        need(not order)
        samples = t["samples"]
        wakes = t["wakes"]
        need(wakes == sorted(wakes) and wakes[0] < base)
        if retry:
            need(
                samples["dropped"] == [0, 3]
                and samples["tokens"]
                == [1, 2, 2, 3, 4, 5, 6, 7, 8, 8, 9, 10, 11, 12, 13]
            )
            for i in (2, 9):
                need(140 <= wakes[i] - wakes[i - 1] < 300)
            need(len(wakes) == 15)
            arms = {"tight": 300, "loss": 0, "signal": 0}
        else:
            need(len(wakes) == (15 if guard and rep == 0 else 13))
            arms = {"tick": 100, "slow": 1000, "signal": 0}
        need(set(t["reads"]) == set(arms) | {"watch"})
        need(all(s in sizes for a in t["reads"].values() for s in a))
        for a, period in arms.items():
            calls = samples[a]
            sources = t["reads"][a]
            holds = [
                (begin, end)
                for key, begin, end, code in t.get("holds", [])
                if key == a and code == -32603
            ]
            need(
                len(holds)
                == int(
                    guard
                    and rep == 0
                    and a in (("signal", "loss") if retry else ("tick",))
                )
            )
            for begin, end in holds:
                need(
                    begin <= end and any(0 <= when - end < 100 for when, _, _ in calls)
                )
            if guard:
                need(1 <= len(sources) <= len(calls) + len(holds))
            else:
                need(len(sources) == len(calls))
            if period:
                planned = list(range(base, base + 6001, period))
            else:
                skipped = ({1, 2, 8, 9} if a == "loss" else {1, 8}) if retry else set()
                planned = [v for i, v in enumerate(wakes) if i not in skipped]
                sources = sources + t["reads"]["watch"]
            need(len(calls) == len(planned))
            found = {}
            total = totals.setdefault(
                a,
                {
                    "hits": 0,
                    "calls": 0,
                    "repeats": 0,
                    "opens": 0,
                    "input": 0,
                    "latency": [],
                    "left": [],
                },
            )
            for due, (start, at, items) in zip(planned, calls):
                need(due <= start <= at <= base + 6200 and len(items) <= 1)
                for sku, rev, price, until in items:
                    need(sku in expected and (rev, price) == (3, 100000))
                    posted, end = expected[sku]
                    need(until == end and posted <= at < end - 1000)
                    if sku in found:
                        total["repeats"] += 1
                    else:
                        found[sku] = at
                        total["latency"].append(at - posted)
                        total["left"].append(end - at - 1000)
            missing = set(expected) - found.keys()
            if a == "slow":
                need(
                    missing
                    == (
                        {"P000", "P001"}
                        if rep == 0
                        else {"P000", "P001", "P002", "P004"}
                    )
                )
            elif a == "loss":
                need(missing == {"P000", "P003"})
            else:
                need(not missing)
            total["hits"] += len(found)
            total["calls"] += len(calls) + len(holds)
            total["opens"] += len(sources)
            total["input"] += sum(sources)
    return totals


def guarded():
    from .catch_renew_roster_kit import guarded as app

    result = {
        "host": check_host(read("host-guard"), app),
        "sdk": check_sdk(read("sdk-guard")),
        "wake": timed(read("wake-guard"), False, app),
        "retry": timed(read("retry-guard"), True, app),
    }
    for k, n in [("mixed", 49), ("dense", 25)]:
        for v in result["sdk"][k].values():
            need(v["checks"]["opens"] == n)
    return result


def summary():
    return {
        "host": check_host(read("host")),
        "sdk": check_sdk(read("sdk")),
        "wake": timed(read("wake"), False),
        "retry": timed(read("retry"), True),
    }


if __name__ == "__main__":
    print(json.dumps({"first": summary(), "guard": guarded()}))
