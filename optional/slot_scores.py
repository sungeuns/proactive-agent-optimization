"""Reconcile each independently timed screen with the frozen model inputs."""

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from itertools import pairwise

from optional.slot_screens import decode
from optional.slots import (
    ARMS,
    BROWSER,
    GRAMMAR,
    MODELS,
    PROMPT,
    RESULTS,
    SCREEN,
    clock,
    digest,
    guess,
    model_inputs,
    panel,
    path_for,
)
from pilot.display import grade
from pilot.display_cli import single_timely
from tools.sale_note import KST, read_hint

REPORT = RESULTS / "slot-scores.json"
READS = (*ARMS, "markdown", "summary")
TYPED = ("time", "offer")
KINDS = ("clean", "stale", "late", "over")
PAIRS = (
    ("plain", "time"),
    ("plain", "offer"),
    ("plain", "line"),
    ("markdown", "summary"),
)


def ensure(valid, why):
    if not valid:
        raise ValueError(why)


def woo_inputs():
    paired = json.loads((RESULTS / "woo-note.json").read_bytes())["paired"]["reviews"]
    observed = {"woo/markdown": [], "woo/description": []}
    for row, spec in zip(paired, panel(), strict=True):
        ensure(row["id"] == spec["id"], "Wrong WooCommerce campaign")
        for field, source, lane in (
            ("html", "fragment", "woo/description"),
            ("markdown", "note_lines", "woo/markdown"),
        ):
            hint = read_hint(row[source].encode(), "Q", markdown=field == "markdown")
            ensure(hint == row[field], "Recomputed guest plan differs")
            value = "SKIP"
            if hint:
                local = datetime.fromtimestamp(hint["start"], KST)
                ensure(
                    local.date().isoformat() == "2030-06-13"
                    and hint["end_exclusive"] - hint["start"] == 120,
                    "Unexpected sales day or interval",
                )
                value = local.strftime("%H:%M")
            observed[lane].append(value)
    return observed


def predictions():
    inputs = model_inputs()
    runs = {}
    for model in sorted(MODELS):
        data = json.loads(path_for(model).read_bytes())
        ensure(
            data["model"] == model
            and data["build"]
            and data["inputs_sha256"] == digest(inputs)
            and data["prompt_sha256"] == digest([PROMPT, GRAMMAR]),
            "Model input changed",
        )
        answers = data["predictions"]
        ensure(list(answers) == list(inputs), "Missing predictions")
        for key, row in answers.items():
            ensure(
                set(row) == set(READS)
                and all(
                    re.fullmatch(r"SKIP|[0-9]{2}:[0-9]{2}", v) for v in row.values()
                ),
                f"Incomplete reader {key}",
            )
        for arm in READS:
            runs[model + "/" + arm] = [row[arm] for row in answers.values()]
    pages = json.loads(BROWSER.read_bytes())["pages"]
    ensure([x["id"] for x in pages] == list(inputs), "Incomplete browser results")
    for arm in TYPED:
        runs["typed/" + arm] = [row[arm] for row in pages]
    runs.update(woo_inputs())
    return runs


def plan(runs):
    return {
        "lanes": list(runs),
        "cases": [
            {
                "id": spec["id"],
                "start": spec["start"],
                "lag": 350 if spec["kind"] == "late" else 0,
                "price": 700001 if spec["kind"] == "over" else 700000,
                "due": [guess(values[i]) for values in runs.values()],
            }
            for i, spec in enumerate(panel())
        ],
    }


def inspect(record, case, offsets):
    due = offsets * 1000
    close = case["deadline"]
    ensure(
        record["scheduled"] is True
        and record["due"] == due
        and record["read"] >= due + 150,
        "Wrong or early read",
    )
    samples = decode(record["frames"])
    result = grade(
        samples=samples,
        start=case["activated"],
        end=close,
        eligible=case["price"] == 700000,
        max_gap=100,
    )
    ensure(record["evidence"] == result, "Changed frame evidence")
    if record["decision"] == "recorded":
        ensure(
            case["price"] == 700000
            and record["revision"] == 2
            and record["read"] <= record["committed"] < close,
            "Invalid qualifying receipt",
        )
    else:
        ensure(
            record["committed"] is None and record["request"] is None,
            "Unexpected dispatch",
        )
    if record["request"] is not None:
        ensure(
            record["committed"] <= record["request"] <= record["accepted"]
            and record["request"] < close,
            "Dispatch out of order",
        )
    grade_name = single_timely(result, close)
    if grade_name == "hit":
        ensure(
            record["request"] is not None
            and result["brackets"][0]["by"] >= record["request"],
            "Positive frame without a matching notification request",
        )
    return {
        "hit": grade_name == "hit",
        "unknown": grade_name == "unknown",
        "outcome": result["outcome"],
        "samples": len(samples),
        "max_gap": max(b[0] - a[0] for a, b in pairwise(samples)),
        "unclassified": result["counts"]["unknown"],
        "flags": result["flags"],
    }


def score(raw):
    runs = predictions()
    frozen = plan(runs)
    ensure(
        raw["virtual"] is True
        and raw["status"] == "complete"
        and raw["lanes"] == frozen["lanes"]
        and raw["max_gap"] == 100
        and raw["slot_ms"] == 9000
        and raw["setup_exited"] <= raw["worker_ready"] < 0
        and sorted(raw["templates"].values()) == ["blank", "exact", "wrong"],
        "Missing setup or invalid lanes",
    )
    trials = {lane: [] for lane in runs}
    for i, (case, expected) in enumerate(
        zip(raw["cases"], frozen["cases"], strict=True)
    ):
        spec = panel()[i]
        ensure(
            all(case[k] == v for k, v in expected.items())
            and case["reverse_ties"] == bool(i % 2)
            and case["start"] * 1000 + case["lag"]
            <= case["activated"]
            < case["deadline"]
            <= case["restored"]
            and case["deadline"] == (case["start"] + 2) * 1000,
            "Campaign drift",
        )
        for name, job, due in zip(runs, case["jobs"], case["due"], strict=True):
            result = inspect(job, case, due)
            value = runs[name][i]
            result.update(
                {
                    "id": case["id"],
                    "kind": spec["kind"],
                    "lang": spec["lang"],
                    "correct": value == clock(case["start"]),
                    "fallback": not bool(re.fullmatch(r"14:0[1-7]", value)),
                }
            )
            trials[name].append(result)
    allrows = [x for rows in trials.values() for x in rows]
    metrics = {}
    for name, items in trials.items():
        metrics[name] = {}
        for kind in KINDS:
            selected = [x for x in items if x["kind"] == kind]
            metrics[name][kind] = {
                "n": len(selected),
                **{
                    field: sum(row[field] for row in selected)
                    for field in ("correct", "hit", "fallback", "unknown")
                },
                "observed": dict(Counter(x["outcome"] for x in selected)),
            }
    pairs = {}
    for model in sorted(MODELS):
        pairs[model] = {}
        for left, right in PAIRS:
            paired = zip(
                trials[model + "/" + left], trials[model + "/" + right], strict=True
            )
            changes = {k: [] for k in ("gained", "lost", "both", "neither", "unknown")}
            for a, b in paired:
                if a["kind"] != "clean":
                    continue
                label = (
                    "unknown"
                    if a["unknown"] or b["unknown"]
                    else {
                        (True, True): "both",
                        (True, False): "lost",
                        (False, True): "gained",
                        (False, False): "neither",
                    }[a["hit"], b["hit"]]
                )
                changes[label].append(a["id"])
            pairs[model][left + "_to_" + right] = changes
    return {
        "scope": "synthetic accelerated replay on private virtual displays",
        "cases": len(raw["cases"]),
        "reads": len(allrows),
        "samples": sum(x["samples"] for x in allrows),
        "largest_gap_ms": max(x["max_gap"] for x in allrows),
        "unclassified": sum(x["unclassified"] for x in allrows),
        "flags": dict(Counter(flag for x in allrows for flag in x["flags"])),
        "arms": metrics,
        "clean_pairs": pairs,
        "evidence_sha256": digest(raw),
        "plan_sha256": digest(frozen),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.plan:
        print(json.dumps(plan(predictions())))
    else:
        report = score(json.loads(SCREEN.read_bytes()))
        if args.check:
            ensure(
                report == json.loads(REPORT.read_bytes()), "Expected a different score"
            )
        else:
            print(json.dumps(report, indent=2))
