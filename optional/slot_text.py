"""How much of the clock task can a reader of these three known templates solve?"""

import json
import re

from optional.slots import BROWSER, RESULTS, clock, digest, model_inputs, panel

REPORT = RESULTS / "slot-text.json"
BLOCK = re.compile(
    r"^(?:## )?SKU Q · [^\n]+\n+[^\n]+\n+"
    r"(?:할인 시간|Discount hours|割引時間) · "
    r"(?P<before>오후 |午後)?(?P<hour>\d{1,2}):(?P<minute>[0-5]\d)"
    r"(?P<after> pm)?(?:부터 | to |から)",
    re.MULTILINE,
)


def opening(text):
    """Post hoc template control for the announced day, target variant and zone."""
    matches = list(BLOCK.finditer(text))
    if len(matches) != 1:
        return "SKIP"
    (match,) = matches
    hour = int(match["hour"])
    if match["before"] and match["after"]:
        return "SKIP"
    if match["before"] or match["after"]:
        if not 1 <= hour <= 12:
            return "SKIP"
        hour = hour % 12 + 12
    if hour > 23:
        return "SKIP"
    return f"{hour:02d}:{match['minute']}"


def run():
    inputs = model_inputs()
    pages = json.loads(BROWSER.read_bytes())["pages"]
    sources = {
        p["id"]: {
            "visible": p["visible"],
            "markdown": inputs[p["id"]]["markdown"],
        }
        for p in pages
    }
    answers = {
        key: {channel: opening(text) for channel, text in pair.items()}
        for key, pair in sources.items()
    }
    clean = [r for r in panel() if r["kind"] == "clean"]
    return {
        "scope": "post hoc, known templates, text only, no display observation",
        "input_sha256": digest(sources),
        "clean": {
            channel: sum(answers[r["id"]][channel] == clock(r["start"]) for r in clean)
            for channel in ("visible", "markdown")
        },
        "answers": answers,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
