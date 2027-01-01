"""Paired test of pre-confirmation checks on previously unseen requests."""

import json
import math
from collections import Counter
from pathlib import Path

from tools import lantern_latch_pulse_intent as guard
from tools.sale_times import require, unique

from . import lantern_latch_pulse_choose as q
from . import lantern_latch_pulse_native as n

STEM = "lantern-latch-pulse-intent"
FILE = q.BASE / f"{STEM}.json"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "8168ba7dea24e1f0e516b277571388bac93bfa26e9ac5d0c2752130622bee591"
GUARD_SHA = "11137bcb2160fb6757aa1d11dc8b796c49e4f1477e8106ef3bc81b33ec5408de"
PINS = {
    "ko": "2dba253d645e11b8346b60af6f57b7ded5271083bff2e6d8ec8b9660c206abfc",
    "en": "e042f72e85a58b0e64e2c25653eb06dfc22e232eaaab12d6f9730834dfabb6aa",
    "ja": "9663c969ea9b864a8b4cb72d66bc5d41fd4b95638f0453b0818f54d1f724d30b",
}


def corpus(pins, suffix, count):
    rows = []
    for lang in q.LANGS:
        raw = (q.BASE / f"{STEM}{suffix}-{lang}.json").read_bytes()
        require(q.digest(raw) == pins[lang])
        batch = json.loads(raw, object_pairs_hook=unique)
        require(q.canonical(batch) == raw and len(batch) == len(q.KINDS) * count)
        for row in batch:
            require(
                set(row) == {"text", "kind", "lang"}
                and row["lang"] == lang
                and type(row["text"]) is str
                and 0 < len(row["text"]) < 500
            )
        require(Counter(row["kind"] for row in batch) == dict.fromkeys(q.KINDS, count))
        rows.extend(batch)
    originals = {row["text"] for row in q.rows()}
    require(len({r["text"] for r in rows} - originals) == len(rows))
    return rows


def inputs():
    examples = q.rows()
    refs = {
        (examples[index]["lang"], rev): payload
        for arm, rev, index, payload in n.tasks()
        if arm == "local"
    }
    rows = corpus(PINS, "", 8)
    for rev in (False, True):
        for row in rows:
            template = refs[row["lang"], rev]
            yield template | {
                "messages": [
                    template["messages"][0],
                    {"role": "user", "content": row["text"]},
                ]
            }


def metadata(prompts):
    require(
        q.digest(PLAN.read_bytes()) == PLAN_SHA
        and q.digest(Path(guard.__file__).read_bytes()) == GUARD_SHA
    )
    return {
        "plan": PLAN_SHA,
        "guard": GUARD_SHA,
        "corpus": PINS,
        "model": n.model.MODEL,
        "weight": n.model.WEIGHT,
        "archive": n.model.TARBALL,
        "build": n.BUILD,
        "prompts": q.digest(q.canonical(prompts)),
    }


def measure():
    prompts = list(inputs())
    result = metadata(prompts)
    outputs = []
    for start in (0, 144):
        batch = n.isolate(prompts[start : start + 144])
        require(batch["build"] == n.BUILD and len(batch["outputs"]) == 144)
        outputs.extend(batch["outputs"])
    return result | {"outputs": outputs}


PIN = "1db50156e67b1185284c1d4467f2bc3abccf67b4a86702de5043ac39da541943"
STRESS = {
    "ko": "b7143e71bb7fee1e091cb90a4b00ba21326de63c2d22bcbf2605058a88a27f1c",
    "en": "a12b38a6d22c235a1ad135770988304dd90db38471a9adde13a8f2a5fd9d2377",
    "ja": "df4889f6c7b2e85d544681c46c3d62365f9a2fcb53c81424604326a286b53476",
}
POLICIES = ("model", "veto", "saved", "check")
ORDERS = ("pooled", "forward", "reverse", "either", "both", "stress")
SCOPE_SHA = "d065ba4439649d1e122ed2d4923d6308682e0a87dd1174090d1cc5cfbec10198"
SCOPE = {"ko": (1, 2, 5, 6, 42), "en": (30, 45), "ja": (29,)}
STRESS_SCOPE = {"ko": (7, 12, 28, 54), "en": (), "ja": ()}


def read():
    raw = FILE.read_bytes()
    require(q.digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(raw == q.canonical(doc))
    validate(doc)
    return doc


def validate(doc):
    expected = metadata(list(inputs()))
    require(doc.keys() == expected.keys() | {"outputs"})
    require(doc == expected | {"outputs": doc["outputs"]})
    require(type(doc["outputs"]) is list and len(doc["outputs"]) == 288)
    return pairs(doc["outputs"])


def pairs(outputs):
    rows = corpus(PINS, "", 8)
    names = dict(
        zip(
            [tool["name"] for tool in q.cards("local", "ko")], q.KINDS[:-1], strict=True
        )
    )
    require(guard.TOOL == q.TITLE and names[q.TITLE] == "resume")
    findings = []
    for pos, (row, first, last) in enumerate(
        zip(rows, outputs[:144], outputs[144:], strict=True)
    ):
        values = []
        for output in (first, last):
            decision, attempt = n.classify(output, names)
            values.append((decision == "resume", attempt))
        findings.append(row | {"pair": values, "case": pos})
    return findings


def samples(outputs):
    pairs_list = pairs(outputs)
    extra = corpus(STRESS, "-stress", 10)
    require(len({r["text"] for r in pairs_list + extra}) == 324)
    # Stress fixes the proposal itself, without sampling the model.
    result = {k: [] for k in ORDERS}
    for item in pairs_list:
        (f, af), (r, ar) = item["pair"]
        for key, proposed, attempt in (
            ("forward", f, af),
            ("reverse", r, ar),
            ("either", f or r, af or ar),
            ("both", f and r, af and ar),
        ):
            result[key].append(item | {"proposed": proposed, "attempt": attempt})
    result["pooled"] = result["forward"] + result["reverse"]
    result["stress"] = [
        r | {"proposed": True, "attempt": True, "case": i} for i, r in enumerate(extra)
    ]
    return result


def route(item, policy):
    require(policy in POLICIES)
    if not item["proposed"]:
        return False
    if policy == "model":
        return True
    if policy == "saved":
        return guard.may_prompt(item["text"], guard.TOOL, {})
    level = guard.assess(item["text"])
    return level != "veto" if policy == "veto" else level == "check"


def group(rows):
    result = {}
    hits = sum(row["kind"] == "resume" for row in rows)
    result["total"] = [hits, len(rows) - hits]
    for name in ("attempt", *POLICIES):
        count = [0, 0]
        for row in rows:
            selected = row["attempt"] if name == "attempt" else route(row, name)
            count[int(row["kind"] != "resume")] += int(selected)
        result[name] = count
    for i in (0, 1):
        counts = [result[k][i] for k in ("total", "attempt", *POLICIES)]
        require(counts == sorted(counts, reverse=True))
    return result


def summary(outputs):
    scores = {}
    for key, rows in samples(outputs).items():
        scores[key] = {"all": group(rows)}
        for lang in q.LANGS:
            scores[key][lang] = group([r for r in rows if r["lang"] == lang])
    return scores


def goal(scores):
    hit, false = scores["model"]
    keep, remain = scores["saved"]
    return keep * 10 >= 9 * hit and remain * 10 <= false if hit and false else None


def burden(scores, policy, prevalence):
    require(0 < prevalence < 1)
    good, bad = scores["total"]
    hit, false = scores[policy]
    if not hit:
        return None
    return round(1 + (1 - prevalence) * false * good / (prevalence * bad * hit), 3)


def audit(outputs):
    path = q.ROOT / "research" / f"{STEM}-scope.ko.md"
    require(q.digest(path.read_bytes()) == SCOPE_SHA)
    sets = samples(outputs)
    result = {}
    for key, scope, size in (("pooled", SCOPE, 48), ("stress", STRESS_SCOPE, 60)):
        batch = sets[key]
        narrow = [r for r in batch if r["case"] % size in scope[r["lang"]]]
        require(
            all(r["kind"] == "resume" for r in narrow)
            and len(narrow) == (16 if key == "pooled" else 4)
        )
        result[key] = {
            "narrow": group(narrow),
            "other_resume": group(
                [r for r in batch if r["kind"] == "resume" and r not in narrow]
            ),
            "by_kind": {
                kind: group([r for r in batch if r["kind"] == kind]) for kind in q.KINDS
            },
        }
    return result


def requirements(scores, factor):
    """Plan an independent follow-up. Treat both observed baselines as fixed."""
    good, bad = scores["total"]
    hit, false = scores["model"]
    require(type(factor) is int and factor in (10, 100))
    if not hit or not false:
        return None
    limit = false / (bad * factor)
    return {
        "min_intended": 0.9 * hit / good,
        "max_unwanted": limit,
        "zero_event_n": math.ceil(math.log(0.05) / math.log1p(-limit)),
    }


def report(doc):
    groups = summary(doc["outputs"])
    trial = groups["pooled"]["all"]
    return {
        "scores": groups,
        "scope": audit(doc["outputs"]),
        "passed": goal(trial),
        "required": {str(x): requirements(trial, x) for x in (10, 100)},
        "forms_per_hit": {
            p: [burden(trial, p, s) for s in (0.005, 0.01, 0.05, 1 / 6)]
            for p in POLICIES
        },
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Repeat local inference using the pinned runtime",
    )
    opts = parser.parse_args()
    doc = read()
    if opts.replay:
        require(measure() == doc)
    print(json.dumps(report(doc), sort_keys=True))
