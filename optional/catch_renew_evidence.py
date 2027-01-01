"""Replay the isolated dispatch screens through the same two-file pilot as a shop."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from . import catch_renew_dispatch as trial
from . import catch_renew_dispatch_pace as pace
from .catch_renew_dispatch import ROOT, need

OUT = ROOT / "results/measured/catch-renew-evidence.json"
CLI = ROOT / "tools/offerwatch_renew_evidence.cjs"
FAILED = OUT.with_name("catch-renew-evidence-clock.json")
FAILED_PIN = "0762a2eb988896377f8580c5449051ed978b254953f5a59f4647ac68810041a8"
FRESH = OUT.with_name("catch-renew-evidence-device.json")
PIN = "245d38d9eec6a7325d4d79b47af9efaeda392d4815a392ed90877438ef7b1cb1"
CLOCKS = ("observed", "offset20", "offset100", "device0", "device20", "device100")
VARIANTS = (*CLOCKS, "noScreen", "oneWon", "receiptsOnly")
COUNTS = {
    "measure": (24, 30, 24, 30),
    "repeat": (20, 18, 20, 18),
    "pace": (18, 27, 18, 27),
}


def project(doc, lane, variant):
    need(variant in VARIANTS)
    arm = "A" if lane < 2 else "B"
    units, evidence = [], []
    error = {"offset20": 20, "offset100": 100}.get(
        variant.replace("device", "offset"), 0
    )
    for event in doc["data"]["events"]:
        slate = event["slate"]
        origin = slate["base"] * 1000 + 1000
        steps = [slot["results"][lane] for slot in event["slots"]]
        revoke = next((r["revoked"] - origin for r in steps if "revoked" in r), None)
        checked = {r["ask"]["sku"]: r for r in steps if "ask" in r}
        for sku in trial.SKUS:
            key = f"UNIT{len(units):04}"
            total = trial.lab.PRICES[sku] + 4000
            end = slate["catalog"][sku]["until"] - origin
            units.append([key, arm, end, revoke, total])
            if variant == "noScreen":
                continue
            cart = None
            if sku in checked:
                r = checked[sku]
                bill = r["quote"]["bill"]
                cart = (
                    [r["host"]["received"] - origin, bill["total"]]
                    if bill["status"] == 201
                    else False
                )
            if isinstance(cart, list) and variant.startswith("device"):
                cart.append("DEVICE")
            series, receipts = [], []
            if variant == "receiptsOnly":
                cart = None
                receipts.append([f"PUSH{len(units):04}", "MESSAGE_DELIVERED"])
            else:
                for t, label in event["frames"][lane]:
                    value = None if label == "unknown" else 0
                    if label == sku:
                        value = total + int(variant == "oneWon")
                    series.append([t - 1000, value])
            evidence.append([key, cart, error, series, receipts])
    return [1, "LOCALRUN", units], [1, "LOCALRUN", evidence]


def score(store, observation, sizes=None):
    with tempfile.TemporaryDirectory() as folder:
        inputs = []
        for name, payload in [("store", store), ("evidence", observation)]:
            path = Path(folder) / f"{name}.json"
            path.write_text(trial.compact(payload), encoding="utf-8")
            inputs.append(path)
        result = subprocess.run(
            ["node", CLI, *inputs], check=True, capture_output=True, timeout=12
        )
        if sizes is not None:
            packed = subprocess.run(
                ["node", CLI, "--compact", *inputs],
                check=True,
                capture_output=True,
                timeout=12,
            ).stdout
            sizes["raw"] += inputs[1].stat().st_size
            sizes["compact"] += len(packed)
            inputs[1].write_bytes(packed)
            need(
                subprocess.check_output(["node", CLI, *inputs], timeout=12)
                == result.stdout
            )
        return json.loads(result.stdout)


def followup(sizes):
    # Keep the two failed measure attempts out of all scores. The first
    # stopped before serialization. The second is pinned for diagnosis.
    need(trial.sha(FAILED.read_bytes()) == FAILED_PIN)
    failed = json.loads(FAILED.read_bytes())
    gaps = [
        [e["case"], lane, t]
        for e in failed["data"]["events"]
        for lane, frames in enumerate(e["frames"])
        for t, k in frames
        if k == "unknown"
    ]
    need(gaps == [["join", 3, 1303], ["miss", 1, 3281]])
    try:
        trial.audit(failed)
    except ValueError:
        pass
    else:
        raise ValueError("Previously excluded run changed")
    need(trial.sha(FRESH.read_bytes()) == PIN)
    doc = json.loads(FRESH.read_bytes())
    rows = trial.audit(doc)
    out = {"excluded_measure_runs": 2, "second_run_unreadable": gaps}
    for category in ("ordinary", "slow"):
        events = [
            e
            for e in doc["data"]["events"]
            if e["case"].startswith("slow") == (category == "slow")
        ]
        need(len(events) == 6)
        part = {"data": {"events": events}}
        out[category] = {}
        for variant in CLOCKS:
            groups = []
            for lane in range(4):
                records = project(part, lane, variant)
                r = score(*records, sizes if variant == "device100" else None)
                g = r["A" if lane < 2 else "B"]
                groups.append([g["s"], g["missLow"], g["u"]])
            out[category][variant] = groups
    out["submitted"] = trial.summary(rows)["statuses"]
    out["totals"] = {
        v: [
            sum(r[k] for label in ("ordinary", "slow") for r in out[label][v])
            for k in range(3)
        ]
        for v in CLOCKS
    }
    return out


def run():
    groups = []
    sizes = {"raw": 0, "compact": 0}
    for doc in trial.verified() + [pace.verified()]:
        rows = trial.audit(doc)
        for lane, expected in enumerate(COUNTS[doc["mode"]]):
            need(
                sum(r["lane"] == lane and r["status"] == "sent" for r in rows)
                == expected
            )
            outcomes = {}
            for variant in VARIANTS:
                store, evidence = project(doc, lane, variant)
                report = score(
                    store, evidence, sizes if variant == "device100" else None
                )
                need(report["status"] == report["hundred"] == "undefined")
                cohort = report[store[2][0][1]]
                need(cohort["n"] == 3 * len(doc["data"]["events"]))
                if variant == "oneWon":
                    need(cohort["reasons"]["wrong"] == expected)
                if variant in ("noScreen", "receiptsOnly"):
                    need(cohort["n"] == cohort["u"] + cohort["reasons"]["blocked"])
                outcomes[variant] = {
                    "shown": cohort["s"],
                    "miss": cohort["missLow"],
                    "unknown": cohort["u"],
                    "reasons": {k: v for k, v in cohort["reasons"].items() if v},
                }
            groups.append(
                {
                    "run": doc["mode"],
                    "lane": lane,
                    "n": cohort["n"],
                    "original": expected,
                    "results": outcomes,
                }
            )
    return {
        "scope": "isolated dispatch replay, marker proxy, synthetic faults, no customer or push observations",
        "totals": {
            v: {
                k: sum(g["results"][v][k] for g in groups)
                for k in ("shown", "miss", "unknown")
            }
            for v in VARIANTS
        },
        "lanes": groups,
        "followup": followup(sizes),
        "device100_bytes": sizes,
    }


def main():
    data = run()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    need(json.loads(OUT.read_bytes()) == data)
    print(data["totals"])


if __name__ == "__main__":
    main()
