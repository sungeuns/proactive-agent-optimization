"""Rehearse nine actual local store edits and one-time display decisions offline."""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import lantern_latch as agent
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_latch as agent


def replay(example, code, cap, withdraw=False):
    init = example["initial"] | {
        "watches": [{"slot": "local", "code": code, "cap": cap}]
    }
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "inbox.db"
        output = []

        def call(op, data, stamp):
            with patch.object(agent.f, "now", return_value=stamp):
                return agent.handle(path, "local", op, data)

        call("init", init, example["registered"])
        for trial in example["cases"]:
            take = trial["decision"]
            stamp = trial["now"]
            call("accept", trial["notice"], trial["arrival"])
            if withdraw or trial["label"] == "withdraw":
                call("withdraw", {"slot": "local"}, stamp)

            def original(request, stamp=stamp):
                rows = call("pending", request, stamp)["ready"]
                agent.need(not call("pending", request, stamp)["ready"])
                return rows[0]["sample_krw"] if rows else None

            current = original(take)
            new = None
            if "new_notice" in trial:
                call("accept", trial["new_notice"], stamp)
                new = original(trial["new_decision"])
            output.append(
                {"case": trial["label"], "first_krw": current, "new_krw": new}
            )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", nargs="?", default="63122")
    parser.add_argument("cap", nargs="?", type=int, default=100000)
    parser.add_argument("--withdraw", action="store_true")
    args = parser.parse_args()
    try:
        raw = (Path(__file__).resolve().parents[1] / "example.json").read_bytes()
        print(
            json.dumps(
                replay(agent.f.parse(raw), args.code, args.cap, args.withdraw), indent=2
            )
        )
    except (OSError, ValueError, KeyError, TypeError, RecursionError, IndexError):
        parser.error(
            "Run from the unpacked kit with an example postcode and positive KRW budget."
        )
