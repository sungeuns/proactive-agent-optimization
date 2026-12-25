"""Prepare operator-reviewed study assignments. No network, tasks or observations."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

INTENTS = ("browse", "interest", "watch")
ARMS = {"pilot": "ABC", "expanded": "ABCDE"}
SCREENS = ("long_positive", "no_change", "revoked")


def template(stage, seed):
    """Permission and control attestations are private inputs, separate from results."""
    slots = {}
    for n in range(1, 2 if stage == "pilot" else 6):
        slots[f"P{n:02d}"] = {
            "benchmark_permitted": False,
            "participant_opt_in": False,
            "arms": {
                arm: {"support_confirmed": False, **dict.fromkeys(SCREENS, "pending")}
                for arm in ARMS[stage]
            },
        }
    result = {"stage": stage, "seed": seed, "slots": slots}
    if stage == "expanded":
        result["pilot_reviewed"] = False
    return result


def validate(data, expected):
    if type(data) is not type(expected):
        raise ValueError("wrong gate type")
    if isinstance(expected, dict):
        if data.keys() != expected.keys():
            raise ValueError("gate fields do not match the study template")
        for name, value in expected.items():
            validate(data[name], value)
    elif expected == "pending":
        if data not in ("pending", "passed", "failed"):
            raise ValueError("unknown screening status")
    elif type(expected) is not bool and data != expected:
        raise ValueError("stage or seed mismatch")


def unique_object(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("duplicate gate field")
    return obj


def plan(stage, seed, gates=None):
    default = template(stage, seed)
    if gates is None:
        gates = default
    validate(gates, default)
    screening, blocks = [], []
    rng = random.Random(seed)
    prefix = "F" if stage == "pilot" else "X"
    for slot in sorted(gates["slots"]):
        spec = gates["slots"][slot]
        arms = spec["arms"]
        failed = any(a[k] == "failed" for a in arms.values() for k in SCREENS)
        authorized = (
            gates.get("pilot_reviewed", True)
            and spec["benchmark_permitted"]
            and spec["participant_opt_in"]
            and not failed
        )
        ready = {}
        for arm in ARMS[stage]:
            state = arms[arm]
            can_screen = authorized and state["support_confirmed"]
            ready[arm] = can_screen and all(state[k] == "passed" for k in SCREENS)
            for control in SCREENS:
                screening.append(
                    {
                        "run_id": f"{prefix}-{slot}-{arm}-{control}",
                        "platform": slot,
                        "arm": arm,
                        "control": control,
                        "intent": "watch",
                        "enabled": can_screen and state[control] == "pending",
                    }
                )
        base = list(ARMS[stage])
        rng.shuffle(base)
        intents = list(INTENTS)
        rng.shuffle(intents)
        for position, intent in enumerate(intents):
            # Pilot balances order across intents. Expansion balances within each
            # platform/intent combination over five independent repeat blocks.
            if stage == "expanded":
                rng.shuffle(base)
            for repeat in range(1, 2 if stage == "pilot" else 6):
                shift = position if stage == "pilot" else repeat - 1
                pair = f"{prefix}-{slot}-{intent}-{repeat}"
                blocks.append(
                    [
                        {
                            "run_id": f"{pair}-{arm}",
                            "pair_id": pair,
                            "platform": slot,
                            "arm": arm,
                            "intent": intent,
                            "repeat": repeat,
                            "enabled": ready[arm],
                        }
                        for arm in base[shift:] + base[:shift]
                    ]
                )
    rng.shuffle(blocks)
    cases = [case for block in blocks for case in block]
    return {
        "kind": "prospective-manual-plan",
        "stage": stage,
        "seed": seed,
        "screening": screening,
        "cases": cases,
        "case_count": len(cases),
        "enabled_cases": sum(c["enabled"] for c in cases),
        "timing": {
            "day_0": "record permission and submit intent",
            "day_1": "apply assigned change and capture merchant truth",
            "days_2_to_7": "observe without reprompting, reconcile and cancel",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=ARMS, default="pilot")
    parser.add_argument("--seed", type=int, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--template", action="store_true", help="Print unapproved gate template."
    )
    group.add_argument("--gates", type=Path, help="Read operator attestations locally.")
    args = parser.parse_args()
    if args.template:
        result = template(args.stage, args.seed)
    else:
        try:
            gates = (
                json.loads(
                    args.gates.read_text(encoding="utf-8"),
                    object_pairs_hook=unique_object,
                )
                if args.gates
                else template(args.stage, args.seed)
            )
            validate(gates, template(args.stage, args.seed))
            result = plan(args.stage, args.seed, gates)
        except (ValueError, OSError, RecursionError):
            parser.error(
                "Cannot validate local gates. Check file, stage, seed and template fields."
            )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
