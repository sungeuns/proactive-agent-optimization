"""Time selected real jobs, intercepting native product.updated eligibility locally."""

import argparse
import json
import time
from pathlib import Path

REPORT = Path(__file__).resolve().parents[2] / "results/woo-hooks.json"
CEILING = 100_000


def readers(phases, end):
    """Post-hoc comparison on the same eligible signals, one product at a time."""
    scores = {
        key: {"hit": 0, "wrong": 0, "miss": 0, "quiet": 0}
        for key in ("during", "during_bounded", "after_bounded")
    }
    for name, phase in phases.items():
        for signal in phase["eligible"]:
            price_ok = signal["stored_price"] <= CEILING
            after = phase["after"]
            candidates = {
                "during": price_ok,
                "during_bounded": price_ok and 0 <= signal["elapsed"] < end,
                "after_bounded": after["price"] <= CEILING
                and 0 <= after["elapsed"] < end,
            }
            opening = name in ("prompt_start", "late_start")
            for key, candidate in candidates.items():
                if opening:
                    label = "hit" if candidate else "miss"
                else:
                    label = "wrong" if candidate else "quiet"
                scores[key][label] += 1
    return scores


def summarize(phases, end):
    return {
        "ceiling": CEILING,
        "readers": readers(phases, end),
        "completed_jobs": sum(len(p["completed"]) for p in phases.values()),
        "sale_callbacks": sum(len(p["callbacks"]) for p in phases.values()),
        "product_updates": sum(len(p["updates"]) for p in phases.values()),
        "eligible": sum(len(p["eligible"]) for p in phases.values()),
        "updates_with_different_prices": sum(
            u["stored_price"] != u["object_price"]
            for p in phases.values()
            for u in p["updates"]
        ),
        "eligible_starts": sum(
            bool(phases[key]["eligible"])
            for key in ("prompt_start", "late_start", "missed")
        ),
    }


def run():
    from .runtime import store

    with store() as request:
        versions = request("versions")
        result = request("hooks", phase="seed")
        end = result["duration"]
        phases = {}
        for phase, target in (
            ("unrelated", None),
            ("early", None),
            ("prompt_start", 0),
            ("duplicate", 2),
            ("late_start", 5),
            ("prompt_end", end),
            ("late_end", end + 3),
            ("missed", end + 4),
        ):
            if target is not None:
                time.sleep(max(0, result["start"] + target - time.time()))
            row = request("hooks", phase=phase)
            mapping = row.pop("mapping")
            if result.setdefault("topic_hooks", mapping) != mapping:
                raise ValueError("Inconsistent product.updated mapping")
            phases[phase] = row
        if phases["early"]["after"]["elapsed"] >= 0 or (
            phases["late_start"]["after"]["elapsed"] >= end
        ):
            raise RuntimeError("Clock overran the assigned windows")
        result["engine"] = {
            k: versions[k] for k in ("wordpress", "woocommerce", "timezone")
        }
        result["phases"] = phases
        result["summary"] = summarize(phases, end)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = run()
    output = json.dumps(result, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
        print(result["summary"])
    elif args.check:
        # Wall-clock start and callback seconds can vary across real executions.
        prior = json.loads(REPORT.read_bytes())
        for key in ("duration", "engine", "scheduled", "topic_hooks", "summary"):
            if prior[key] != result[key]:
                raise SystemExit(f"Scheduled-sale {key} changed")
        print(result["summary"])
    else:
        print(output, end="")
