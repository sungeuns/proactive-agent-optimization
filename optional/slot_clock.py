"""Exploratory paired clock check. Replace only the visible 12-hour times."""

import json
import re

from optional.slots import (
    GRAMMAR,
    MODELS,
    PROMPT,
    RESULTS,
    digest,
    infer,
    page,
    panel,
    readability,
)

MODEL = "qwen3-1.7b"
REPORT = RESULTS / "slot-clock.json"


def changed():
    return {
        row["id"]: page(dict(row, twelve=False), "plain")
        for row in panel()
        if row["kind"] == "clean" and row["twelve"]
    }


def run(extracts=None):
    raw = changed()
    if extracts is None:
        extracts = readability(list(raw.values()))
    markdown = {
        key: item["markdown"] for key, item in zip(raw, extracts["pages"], strict=True)
    }
    answers = {}
    build = None
    for i, key in enumerate(raw):
        answers[key] = {}
        order = ("plain", "markdown")
        for arm in order if i % 2 == 0 else order[::-1]:
            data = (raw if arm == "plain" else markdown)[key]
            value, stop, version = infer(
                MODELS[MODEL],
                MODEL,
                [
                    {"role": "system", "content": PROMPT},
                    {"role": "user", "content": data},
                ],
                grammar=GRAMMAR,
                limit=16,
            )
            if (
                stop != "stop"
                or not re.fullmatch(r"SKIP|[0-9]{2}:[0-9]{2}", value)
                or (build and build != version)
            ):
                raise ValueError("Incomplete clock experiment")
            build = version
            answers[key][arm] = value
    return {
        "model": MODEL,
        "build": build,
        "markdown": markdown,
        "input_sha256": digest([raw, markdown, PROMPT, GRAMMAR]),
        "answers": answers,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
