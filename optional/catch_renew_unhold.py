"""Reconcile anonymous Woo observations with physical rows, hooks and cart results."""

import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import median

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
PLAN = ROOT / "research/catch-renew-unhold-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-unhold.json"
PLAN_SHA = "a7a711eb40070f98f44b069beee4023252e011235cdf6051e2cdc8443c7cabdd"
RAW_SHA = "34e30253138b34bbe87a73048704e56b757657429660ea616d1843e3d12a27c2"
PIN = "b2ec6c0486cf46d027b726940a27a0bec0f9c5328340905c3241d40e6efd3a97"
KEYS = "ABCDEFGH"
SCHEDULE = {
    0: [("reserve", k) for k in KEYS],
    7: [("cancel", "A")],
    13: [("direct", "B")],
    18: [("cancel", "C"), ("reserve", "C2")],
    20: [("reserve", "D")],
    29: [("cancel", "C2")],
    32: [("direct", "H")],
    34: [("reserve", "H2")],
    60: [("reserve", "F2")],
    74: [("direct", "F2")],
}
PRODUCT = (
    "woocommerce_update_product",
    "woocommerce_product_set_stock",
    "woocommerce_product_set_stock_status",
    "woocommerce_product_object_updated_props",
)
METHODS = (
    "product",
    "cancel",
    "cancel_checked",
    "assume",
    "timer",
    "integrated",
    "poll1",
    "poll5",
    "poll15",
    "hybrid5",
    "hybrid15",
    "poll2",
    "poll3",
    "hybrid2",
    "hybrid3",
    "hybrid6",
)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent hold evidence")


def encode(data):
    return (
        json.dumps(data, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        + "\n"
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    need(sha(PLAN.read_bytes()) == PLAN_SHA)
    paths = [
        PLAN,
        HERE / "catch_renew_unhold.php",
        HERE / "catch_renew_unhold_live.py",
        HERE / "catch_renew_unhold_run.sh",
        HERE / "woo" / "bootstrap.php",
        HERE / "woo" / "patch.php",
        Path(runtime.__file__),
    ]
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in paths
    } | runtime.PACKAGES


def view(s, k, ledger, after, until):
    t, u, on_hand, held, lines = s
    need(after <= t <= u < until and on_hand == 1)
    expected = [
        [alias, created, due, int(due > t // 1000)]
        for alias, (created, due) in ledger.items()
        if alias[0] == k
    ]
    need(lines == expected and held == sum(r[3] for r in lines) and 0 <= held <= 1)
    return u


def observe(raw):
    versions = raw["versions"]
    need(
        versions["wordpress"] == "7.2"
        and versions["woocommerce"] == versions["db_schema"] == "11.4.1"
    )
    need(raw["seed"]["counts"] == [11, 11, 0, 0])
    base = raw["base"]
    last = raw["seed"]["at"]
    ledger = {}
    cancelled = 0
    hook_counts = Counter()
    observations = {k: [] for k in KEYS}
    for i, r in enumerate(raw["ticks"]):
        target = (base + i) * 1000
        need(r["tick"] == i and r["db"] == base + i)
        need(last <= r["begin"] <= r["end"] < target + 1000)
        t = max(target + 50, r["begin"])
        for k, s in zip(KEYS, r["pre"], strict=True):
            t = view(s, k, ledger, t, target + 1000)
        for action, (op, alias) in zip(r["acts"], SCHEDULE.get(i, []), strict=True):
            kind, key, a, b, s = action
            need((kind, key) == (op, alias) and max(t, target + 170) <= a <= b)
            if op == "reserve":
                due = base + i + (120 if alias == "G" else 60)
                stamp = ledger[alias][0] if alias in ledger else base + i
                ledger[alias] = (stamp, due)
            else:
                need(alias in ledger)
                del ledger[alias]
                cancelled += int(op == "cancel")
            t = view(s, key[0], ledger, b, target + 1000)
        need(r["counts"] == [11, 11 - cancelled, cancelled, len(ledger)])
        t = max(t, target + 550)
        for k, s in zip(KEYS, r["receipt"], strict=True):
            t = view(s, k, ledger, t, target + 1000)
        for k, c in zip("_" + KEYS, r["cart"], strict=True):
            a, b, status, data = c
            need(t <= a <= b <= r["end"])
            if k == "_":
                need(status == 200 and data == [])
            else:
                if status == 201:
                    need(data == ["UH-" + k, 1, 1, 30000, 30000])
                else:
                    need(
                        status == 400
                        and data == "woocommerce_rest_product_partially_out_of_stock"
                    )
                need((status == 201) == (r["receipt"][KEYS.index(k)][3] == 0))
                observations[k].append(status == 201)
            t = b
        for op, alias, begin, end, _ in r["acts"]:
            if op == "cancel":
                selected = [
                    e
                    for e in r["events"]
                    if e[1] == alias and (e[0].startswith("cancel") or e[0] == "status")
                ]
                need([e[0] for e in selected] == ["cancel10", "cancel20", "status"])
                before, after, status = selected
                need(
                    begin
                    <= before[2]
                    <= before[3][0]
                    <= before[3][1]
                    <= after[2]
                    <= after[3][0]
                    <= after[3][1]
                    <= status[2]
                    <= end
                )
                need(
                    before[3][2:4] == [1, 0]
                    and before[3][4]
                    == next(
                        v for k, v in zip(KEYS, r["pre"], strict=True) if k == alias[0]
                    )[4]
                )
                need(after[3][2:] == [1, 0, []])
        for e in r["events"]:
            name, key, stamp, *details = e
            need(r["begin"] <= stamp <= r["end"] and key[0] in KEYS)
            hook_counts[name] += 1
            if name in ("cancel10", "cancel20"):
                need(("cancel", key) in SCHEDULE[i] and len(details) == 1)
                need(stamp <= details[0][0] <= details[0][1] <= r["end"])
            elif name == "status":
                need(
                    ("cancel", key) in SCHEDULE[i]
                    and details == ["checkout-draft", "cancelled"]
                )
            else:
                need(name in (*PRODUCT, "note") and not details)
        last = r["end"]
    end = raw["closed"]
    need(
        len(raw["ticks"]) == 85 and end["at"] >= last and end["counts"] == [0, 0, 0, 0]
    )
    need(end["checks"] == [2, 1] and end["control"])
    need(
        all(
            name in PRODUCT and k == "A" and last <= stamp <= end["at"]
            for name, k, stamp in end["control"]
        )
    )
    intervals = {}
    for k, accepted in observations.items():
        need(not accepted[0])
        starts = [i for i, yes in enumerate(accepted) if yes and not accepted[i - 1]]
        need(len(starts) <= 1)
        intervals[k] = (
            [starts[0], max(i for i, x in enumerate(accepted) if x)] if starts else None
        )
    return {
        "intervals": intervals,
        "cart_ok": sum(sum(a) for a in observations.values()),
        "hooks": dict(hook_counts),
        "control": dict(Counter(e[0] for e in end["control"])),
    }


def expiry(view, base):
    return min((due - base for _, _, due, live in view[4] if live), default=None)


def cadence(method):
    if method.startswith(("poll", "hybrid")):
        interval = int(method[4:] if method.startswith("poll") else method[6:])
        need(1 <= interval <= 84)
        return interval
    need(method in METHODS)
    return 0


def decide(raw, method, offset=0):
    period = cadence(method)
    need(0 <= offset < max(1, period))
    base = raw["base"]
    armed = method in ("timer", "integrated") or method.startswith("hybrid")
    listen = method in ("cancel_checked", "timer", "integrated") or method.startswith(
        "hybrid"
    )
    picks = {}
    reads = []
    timers = {
        k: expiry(v, base)
        for k, v in zip(KEYS, raw["ticks"][0]["receipt"], strict=True)
    }
    for r in raw["ticks"][1:]:
        i = r["tick"]
        for k, receipt in zip(KEYS, r["receipt"], strict=True):
            if k in picks:
                continue
            events = [e for e in r["events"] if e[1][0] == k]
            cancel = next((e for e in events if e[0] == "cancel20"), None)
            product = any(e[0] in PRODUCT for e in events)
            direct = any(
                op == "direct" and alias[0] == k for op, alias, *rest in r["acts"]
            )
            alarm = timers[k] is not None and i >= timers[k]
            if method in ("cancel", "assume") and cancel:
                reads.append([i, k, "callback"])
                if cancel[3][3] == 0:
                    picks[k] = [i, "callback"]
                    continue
            if method == "assume" and alarm:
                picks[k] = [i, "original_due"]
                continue
            triggers = []
            if product:
                triggers.append("product")
            if listen and cancel:
                triggers.append("cancel")
            if method == "integrated" and direct:
                triggers.append("direct")
            if armed and alarm:
                triggers.append("due")
            if period and i % period == offset:
                triggers.append("periodic")
            if not triggers:
                continue
            reason = "+".join(triggers)
            reads.append([i, k, reason])
            if receipt[3] == 0:
                picks[k] = [i, reason]
            elif armed:
                timers[k] = expiry(receipt, base)
    return {"picks": picks, "reads": reads}


def score(raw, intervals, decision):
    labels = {}
    lag = {}
    for k in KEYS:
        pick = decision["picks"].get(k)
        interval = intervals[k]
        if not pick:
            labels[k] = "miss" if interval else "closed"
            continue
        i = pick[0]
        if not interval or not interval[0] <= i <= interval[1]:
            labels[k] = "blocked"
        else:
            labels[k] = "timely" if i < interval[0] + 3 else "late"
            idx = 1 + KEYS.index(k)
            lag[k] = (
                raw["ticks"][i]["cart"][idx][1]
                - raw["ticks"][interval[0]]["cart"][idx][1]
            )
    counts = Counter(labels.values())
    return {
        "labels": labels,
        "lag_ms": lag,
        "counts": {
            k: counts[k] for k in ("timely", "late", "blocked", "miss", "closed")
        }
        | {
            "checks": len(decision["reads"]),
            "tries": len(decision["picks"]),
            "wakes": len(
                {r[0] for r in decision["reads"]}
                | {r[0] for r in decision["picks"].values()}
            ),
        },
    }


def search(raw, intervals):
    """A full-score fixed cadence must sample H while it is free. Other phases cannot qualify."""
    need(intervals["H"] == [32, 33])
    need(
        not any(
            e[1][0] == "H" and e[0] in (*PRODUCT, "cancel20")
            for r in raw["ticks"]
            for e in r["events"]
        )
    )
    need(expiry(raw["ticks"][0]["receipt"][-1], raw["base"]) > 33)
    need(all(expiry(r["receipt"][-1], raw["base"]) > 33 for r in raw["ticks"][:32]))
    result = {}
    for family in ("poll", "hybrid"):
        qualified = []
        for period in range(1, 85):
            for off in sorted({32 % period, 33 % period}):
                decision = decide(raw, family + str(period), off)
                marks = score(raw, intervals, decision)["counts"]
                if marks["timely"] == 7 and marks["blocked"] == 0:
                    qualified.append([period, off, marks["checks"], marks["wakes"]])
        result[family] = qualified
    return result


def analyze(raw):
    observation = observe(raw)
    policies = {}
    bounds = {}
    for method in METHODS:
        runs = []
        for offset in range(max(1, cadence(method))):
            simulation = decide(raw, method, offset)
            result = score(raw, observation["intervals"], simulation)
            runs.append({"phase": offset, **simulation, **result})
        policies[method] = runs
        bounds[method] = {}
        for key in runs[0]["counts"]:
            values = [r["counts"][key] for r in runs]
            bounds[method][key] = [min(values), median(values), max(values)]
    return {
        "observed": observation,
        "policies": policies,
        "bounds": bounds,
        "posthoc": search(raw, observation["intervals"]),
    }


def package(raw):
    return {
        "sources": sources(),
        "raw_sha256": sha(encode(raw)),
        "raw": raw,
        **analyze(raw),
    }


def audit(doc):
    need(sha(encode(doc["raw"])) == RAW_SHA == doc["raw_sha256"])
    need(doc == package(doc["raw"]))
    return doc["observed"], {k: v[0]["counts"] for k, v in doc["policies"].items()}


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        raw = subprocess.check_output(
            ["sh", HERE / "catch_renew_unhold_run.sh"], cwd=ROOT
        )
        sys.stdout.buffer.write(encode(package(json.loads(raw))))
    elif len(sys.argv) == 1:
        print(audit(read()))
    else:
        raise SystemExit("Usage: python3 -B -m optional.catch_renew_unhold [--live]")
