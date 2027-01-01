"""Add a pre-opened local invalidation stream to the isolated price-cap trial."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_honour_live as run

CASES = {
    "stable": "stable",
    "covered": "full",
    "fee": "fee",
    "stock": "stock",
    "blind": "stock",
    "lostFee": "fee",
    "lostStock": "stock",
    "lostBlind": "stock",
    "cancel": "stable",
    "outage": "stable",
}


def measure(browser, rep, smoke):
    with run.store.environment() as ask:
        result = {
            "versions": ask("versions"),
            "ids": ask("honour", op="setup"),
            "trials": [],
        }
        original = run.write
        cases = list(CASES)[:: -1 if rep else 1]

        def emit(pipe, msg):
            if msg.get("op") == "run":
                msg["mode"] = mode
            original(pipe, msg)

        for mode in ["fee", "lostBlind"] if smoke else cases:
            with tempfile.TemporaryDirectory() as tmp, patch.object(run, "write", emit):
                t = run.episode(ask, browser, Path(tmp), "back", CASES[mode], rep)
                t["mode"] = mode
                p = t["page"]
                result["trials"].append(t)
                print(
                    rep,
                    mode,
                    t["change"]["at"] - p["start"],
                    p["requested"],
                    [v["hidden"] for v in p["rows"]],
                    flush=True,
                )
        result["end"] = ask("honour", op="close")
    return result


if __name__ == "__main__":
    with (
        patch.object(run, "measure", measure),
        patch.object(run, "JS", run.HERE / "catch_renew_honour_notice.cjs"),
    ):
        run.main()
