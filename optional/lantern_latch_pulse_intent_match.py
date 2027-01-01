"""Scope-only follow-up on a separate balanced corpus. Never invoke a chosen tool."""

import argparse
import copy
import json
from collections import Counter

from tools.sale_times import require, unique

from . import lantern_latch_pulse_choose as q
from . import lantern_latch_pulse_intent as study
from . import lantern_latch_pulse_native as n

STEM = study.STEM + "-match"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "947b49ca83b1b0412a639d438a7a8d31cc24355bc46d07cf13bb67408cd1214c"
ROWS = q.BASE / f"{STEM}.json"
ROW_SHA = "43e63a7e205fd79b315bcf103ff3a8ed68d8fb19f9a9401f7521f24d45a4877d"
FILE = q.BASE / f"{STEM}-model.json"
PIN = "50b1ab2eba20b52cc1bdb55799dd9e6a7aac94544a91e471486d44e6527972e7"
ARMS = ("current", "scope")
KINDS = ("detail", "history", "settings", "count", "product", "quote")


def rows():
    raw = ROWS.read_bytes()
    batch = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == ROW_SHA and q.canonical(batch) == raw)
    for row in batch:
        require(
            set(row) == {"lang", "text", "kind"}
            and type(row["text"]) is str
            and 0 < len(row["text"]) < 500
        )
    require(
        Counter((r["lang"], r["kind"]) for r in batch)
        == {
            (l, k): 6 if k == "resume" else 1
            for l in q.LANGS
            for k in ("resume", *KINDS)
        }
    )
    previous = (
        q.rows()
        + study.corpus(study.PINS, "", 8)
        + study.corpus(study.STRESS, "-stress", 10)
    )
    require(len({r["text"] for r in [*previous, *batch]}) == 432)
    return [r for lang in q.LANGS for r in batch if r["lang"] == lang]


def inputs():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    descriptions = dict(
        zip(
            q.LANGS,
            [s[2:] for s in PLAN.read_text().splitlines() if s.startswith("- ")],
            strict=True,
        )
    )
    templates = list(study.inputs())[:144]
    refs = {
        r["lang"]: p
        for r, p in zip(study.corpus(study.PINS, "", 8), templates, strict=True)
    }
    for arm in ARMS:
        for row in rows():
            lang = row["lang"]
            payload = copy.deepcopy(refs[lang])
            payload["messages"][1]["content"] = row["text"]
            tool = payload["tools"][1]["function"]
            require(tool["name"] == q.TITLE and tool["description"] == q.DETAIL[lang])
            if arm == "scope":
                tool["description"] = descriptions[lang]
            yield payload


def metadata(prompts):
    return study.metadata(prompts) | {"plan": PLAN_SHA, "corpus": ROW_SHA}


def measure():
    prompts = list(inputs())
    batch = n.isolate(prompts)
    require(batch["build"] == n.BUILD and len(batch["outputs"]) == 72)
    return metadata(prompts) | batch


def samples(outputs):
    batch = rows()
    names = dict(
        zip(
            [tool["name"] for tool in q.cards("local", "ko")], q.KINDS[:-1], strict=True
        )
    )
    require(type(outputs) is list and len(outputs) == 72)
    arms = {}
    for i, key in enumerate(ARMS):
        arms[key] = []
        for item, out in zip(batch, outputs[i * 36 : i * 36 + 36], strict=True):
            decision, attempt = n.classify(out, names)
            arms[key].append(
                item | {"proposed": decision == "resume", "attempt": attempt}
            )
    return arms


def report(doc):
    sets = samples(doc["outputs"])
    scores = {}
    for arm, batch in sets.items():
        scores[arm] = {"all": study.group(batch)}
        for lang in q.LANGS:
            scores[arm][lang] = study.group([r for r in batch if r["lang"] == lang])
    for policy in ("model", "saved"):
        changes = Counter(
            ("target" if a["kind"] == "resume" else "outside")
            + "_"
            + str(int(study.route(a, policy)))
            + str(int(study.route(b, policy)))
            for a, b in zip(*sets.values(), strict=True)
        )
        scores["pairs_" + policy] = dict(changes)
    return scores


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    require(doc == metadata(list(inputs())) | {"outputs": doc["outputs"]})
    samples(doc["outputs"])
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    opts = parser.parse_args()
    doc = read()
    if opts.replay:
        require(measure() == doc)
    print(json.dumps(report(doc), sort_keys=True))
