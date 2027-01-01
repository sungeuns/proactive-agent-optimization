"""Package an offline, Korean comparison of frozen local routing results."""

import argparse
import base64
import json

from . import lantern_latch_pulse_assistant_kit as kit
from . import lantern_latch_pulse_choose as choose
from . import lantern_latch_pulse_confirm_trial as trial
from . import lantern_latch_pulse_intent as study
from . import lantern_latch_pulse_intent_deadline as deadline
from . import lantern_latch_pulse_intent_match as match
from . import lantern_latch_pulse_native as native
from . import lantern_latch_pulse_review_kit as direct

TEMPLATE = kit.ROOT / "tools/lantern_latch_pulse_assistant_template.html"
PAGE = kit.ROOT / "docs/lantern-latch-pulse-assistant.ko.html"


def data():
    scores = {}
    for mode, mod in (("choice", choose), ("native", native)):
        summary = mod.summary(mod.read()["outputs"])
        scores[mode] = {}
        for order in ("forward", "reverse"):
            groups = scores[mode][order] = {}
            for lang in ("all", *choose.LANGS):
                group = groups[lang] = {}
                for arm in ("generic", "local"):
                    row = summary[arm][order]
                    if lang != "all":
                        row = row["by_lang"][lang]
                    target = row["cases"] // len(choose.KINDS)
                    group["total"] = [target, row["cases"] - target]
                    group[arm] = [row["hits"], row["false"]]
    labels = {
        k: [kit.assistant.LABEL[k], kit.assistant.REQUEST[k]] for k in choose.LANGS
    }
    history = trial.read()
    choose.require(history["zip"] == choose.digest(kit.build()))
    return {
        "labels": labels,
        "scores": scores,
        "permissions": history["protocols"][kit.assistant.MODERN],
        "rates": history["forms_per_intended"],
    }


def evidence():
    scores = study.summary(study.read()["outputs"])
    follow = match.report(match.read())
    scores.update({key: follow[key] for key in match.ARMS})
    timing = deadline.report()
    rows = {
        **timing["screen"],
        "relay": timing["relay"],
        "repeat": timing["relay_repeat"],
    }
    return {
        "study": scores,
        "required": {
            str(x): study.requirements(scores["pooled"]["all"], x) for x in (10, 100)
        },
        "deadlines": {
            key: [row["eligible"], row["with_reserve"]["window_ms"]]
            for key, row in rows.items()
        },
    }


def render():
    body = json.dumps(data(), ensure_ascii=False, separators=(",", ":"))
    choose.require("<" not in body and len(body) < 8192)
    extra = json.dumps(evidence(), ensure_ascii=False, separators=(",", ":"))
    choose.require("<" not in extra and len(extra) < 16384)
    action = direct.build()
    blob = kit.build()
    html = (
        TEMPLATE.read_text()
        .replace("@@DATA@@", body)
        .replace("@@MEASUREMENTS@@", extra)
        .replace("@@REVIEW@@", base64.b64encode(action).decode())
        .replace("@@REVIEW_HASH@@", choose.digest(action))
        .replace("@@REVIEW_SIZE@@", f"{len(action):,}")
        .replace("@@HASH@@", choose.digest(blob))
        .replace("@@SIZE@@", f"{len(blob):,}")
        .replace("@@KIT@@", base64.b64encode(blob).decode())
    )
    for tag in ("style", "script"):
        text = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0]
        html = html.replace("@@" + tag.upper() + "@@", kit.base.sha(text))
    choose.require("@@" not in html)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = render()
    if args.write:
        choose.require(PAGE.resolve() == PAGE)
        PAGE.write_bytes(result)
    choose.require(PAGE.read_bytes() == result)
    print(PAGE.name, len(result))
