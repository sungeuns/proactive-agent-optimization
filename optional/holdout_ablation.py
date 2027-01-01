"""Post hoc removal of the worked example from the frozen merchant-reading prompt."""

import argparse
import hashlib
import json

from . import holdout_model as primary

REPORT = primary.REPORT.with_name("holdout-ablation.json")
BASE_SHA = "12dea69a1d23212abec33c23d9e8f172d82bb9c931ff50174b1ead17cb28707f"
EXAMPLE = "78000 20320714 095204 KST"
SUFFIX = " Example format: " + EXAMPLE
PROMPT = primary.PROMPT.removesuffix(SUFFIX)
REQUESTS_SHA = "c936cab533dc81cd3f65600d36f2bc19fd253ae9df15c768359b9fd160962e49"


def load_primary():
    raw = primary.REPORT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_SHA:
        raise ValueError("Different primary evidence")
    baseline = json.loads(raw)
    primary.verify(baseline)
    return baseline


def plan():
    calls = []
    for i, arm, (prompt, body, grammar) in primary.calls(primary.panel()):
        if prompt != PROMPT + SUFFIX:
            raise ValueError("Cannot remove exactly the original example")
        calls.append((i, arm, [PROMPT, body, grammar]))
    digest = hashlib.sha256(
        json.dumps([msg for _, _, msg in calls]).encode()
    ).hexdigest()
    if digest != REQUESTS_SHA:
        raise ValueError("Changed ablation inputs or order")
    return calls


def paired(before, after):
    changes = {}
    echoes = {}
    for name, data in (("with_example", before), ("without_example", after)):
        raw = [reading["raw"] for row in data for reading in row["readings"].values()]
        echoes[name] = {
            "n": len(raw),
            "example_price": sum(answer.startswith("78000 ") for answer in raw),
            "whole_example": raw.count(EXAMPLE),
        }
    for group in ("fixed", "varied", "control"):
        expected = "correct_skip" if group == "control" else "exact"
        changes[group] = {}
        for arm in ("text",) if group == "control" else primary.ARMS:
            pairs = [
                (
                    a["readings"][arm]["grade"] == expected,
                    b["readings"][arm]["grade"] == expected,
                )
                for a, b in zip(before, after, strict=True)
                if a["group"] == group
            ]
            changes[group][arm] = {
                "n": len(pairs),
                "both_correct": pairs.count((True, True)),
                "both_failed": pairs.count((False, False)),
                "gained": pairs.count((False, True)),
                "lost": pairs.count((True, False)),
            }
    return {"paired_by_prompt": changes, "echoes": echoes}


def report(baseline, trace):
    # Same grading, panel and rotation. Identify the actual post hoc requests separately.
    data = primary.report(trace)
    data["primary_protocol_sha256"] = data.pop("protocol_sha256")
    data["requests_sha256"] = REQUESTS_SHA
    data["primary_file_sha256"] = BASE_SHA
    data["posthoc"] = True
    data["prompt"] = PROMPT
    data["removed_suffix"] = SUFFIX
    data.update(paired(baseline["rows"], data["rows"]))
    return data


def verify(data):
    baseline = load_primary()
    answers = [data["rows"][i]["readings"][arm]["raw"] for i, arm, _ in plan()]
    expected = report(baseline, {"build": data["build"], "outputs": answers})
    if json.dumps(expected, sort_keys=True) != json.dumps(data, sort_keys=True):
        raise ValueError("Ablation evidence, inputs or paired changes do not match")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--save", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        data = json.loads(REPORT.read_bytes())
        verify(data)
    else:
        baseline = load_primary()
        data = report(baseline, primary.isolate([msg for _, _, msg in plan()]))
        REPORT.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(json.dumps({k: data[k] for k in ("paired_by_prompt", "echoes")}))


if __name__ == "__main__":
    main()
