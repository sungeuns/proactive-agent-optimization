"""Exploratory prompt sensitivity on the two distinct extracted Markdown inputs."""

import json
import re

from optional.slot_probe import GRAMMAR, INSTRUCTIONS, MODEL
from optional.slots import MODELS, RESULTS, digest, infer, model_inputs

REPORT = RESULTS / "slot-short.json"
PROMPT = INSTRUCTIONS["short"]
ARMS = ("markdown", "summary")


def sources():
    return {
        key: {arm: payloads[arm] for arm in ARMS}
        for key, payloads in model_inputs().items()
    }


def run():
    inputs = sources()
    answers = {}
    build = None
    for i, (key, pages) in enumerate(inputs.items()):
        answers[key] = {}
        for arm in ARMS[::-1] if i % 2 else ARMS:
            value, stop, version = infer(
                MODELS[MODEL],
                MODEL,
                [
                    {"role": "system", "content": PROMPT},
                    {"role": "user", "content": pages[arm]},
                ],
                grammar=GRAMMAR,
                limit=16,
            )
            if (
                stop != "stop"
                or not re.fullmatch(r"SKIP|[0-9]{2}:[0-9]{2}", value)
                or (build and build != version)
            ):
                raise ValueError("Incomplete sensitivity run")
            build = version
            answers[key][arm] = value
    return {
        "model": MODEL,
        "build": build,
        "input_sha256": digest([inputs, PROMPT, GRAMMAR]),
        "answers": answers,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
