"""Print only offline decisions for the fixed synthetic example, never call a site."""

import json
from pathlib import Path

from tools import offerwatch_renew_bell as reader

BASE = Path(__file__).resolve().parent


def main():
    context = json.loads((BASE / "private-example.json").read_bytes())
    since, at = context["since"], context["at"]
    choices = {}
    for mode in reader.MODES:
        body = (BASE / f"{mode}.html").read_text("ascii")
        rows = reader.parse(body, at)
        choices[mode] = reader.choose(rows, since, at, True)
        if mode == "plain":
            choices["visit"] = reader.choose(rows, since, at, True, context["middle"])
    reader.require(choices == context["picks"])
    print(json.dumps({"candidates": choices, "sent": 0, "orders": 0}))


if __name__ == "__main__":
    main()
