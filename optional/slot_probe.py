"""Post-hoc abstention check. Does the original grammar allow a numeric reply?"""

import json
import re

from optional.slots import GRAMMAR, MODELS, PROMPT, RESULTS, digest, infer, model_inputs

MODEL = "qwen3-0.6b"
REPORT = RESULTS / "slot-probe.json"
INSTRUCTIONS = {
    "original": PROMPT,
    "example": PROMPT
    + """
Example data: SKU Q · Start 09:38 · End 10:00 · KST
Example answer: 09:38""",
    "short": "Start time only for SKU Q in Seoul. Copy the 24-hour HH:MM. If absent, return SKIP.",
}


def questions():
    inputs = model_inputs()
    return {
        "simple": (
            "SKU Q sale in Seoul on 13 June 2030 starts at 11:26 and ends at 11:28.",
            "11:26",
        ),
        "clock": ("SKU Q · 2030-06-13 · Start 17:15 · End 17:17 · KST", "17:15"),
        "clock_2": ("SKU Q · 2030-06-13 · Start 20:07 · End 20:09 · KST", "20:07"),
        "other": ("SKU S · 2030-06-13 · Start 19:33 · End 19:35 · KST", "SKIP"),
        "missing": ("SKU Q shipping price available on request.", "SKIP"),
        "conflict": ("SKU Q · Start 16:33 · KST. SKU Q · Start 19:33 · KST.", "SKIP"),
        "english": (inputs["S06"]["markdown"], "14:04"),
        "korean": (inputs["S01"]["summary"], "14:01"),
        "japanese": (inputs["S09"]["summary"], "14:05"),
    }


def run():
    prompts = questions()
    outputs = {}
    build = None
    for label, instruction in INSTRUCTIONS.items():
        answers = {}
        for key, (data, _) in prompts.items():
            answer, stop, version = infer(
                MODELS[MODEL],
                MODEL,
                [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": data},
                ],
                grammar=GRAMMAR,
                limit=16,
            )
            if (
                stop != "stop"
                or not re.fullmatch(r"SKIP|[0-9]{2}:[0-9]{2}", answer)
                or (build and build != version)
            ):
                raise ValueError("Incomplete diagnostic")
            build = version
            answers[key] = answer
        outputs[label] = answers
    return {
        "model": MODEL,
        "build": build,
        "input_sha256": digest([prompts, INSTRUCTIONS, GRAMMAR]),
        "answers": outputs,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
