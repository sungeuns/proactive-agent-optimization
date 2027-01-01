"""Private WooCommerce expiry study. Must run through the restricted lab shell."""

import json
import sys
import time
from pathlib import Path

from . import catch_renew_capture_live as cap

need, ms = cap.need, cap.millis
CASES = ("delayed", "batch", "same", "extend", "cancel", "return", "refresh")


def wait(at):
    time.sleep(max(0, at - ms()) / 1000)


def flags(ask):
    d = ask.lab / "capture"
    history = json.loads((d / "history").read_bytes())
    return {
        "stop": (d / "stop").exists(),
        "pending": (d / "pending").exists(),
        "history": history,
    }


def bridge():
    # Only extend the isolated temporary control copied by cap.store. The
    # installed MU plugin and all original study sources stay unmodified.
    folder = cap.runtime.HERE.resolve()
    need(folder.parent == Path("/tmp") and folder.name.startswith("tmp"))
    file = folder / "capture.php"
    source = file.read_text()
    marker = "ow_reply(cap_input($input));"
    need(source.count(marker) == 1)
    (folder / "cron.php").write_bytes(
        Path(__file__).with_name("catch_renew_cron.php").read_bytes()
    )
    file.write_text(
        source.replace(
            marker,
            "if (($input['op']??null)==='cron') require __DIR__.'/cron.php';\n"
            + marker,
        )
    )


def trial(case):
    with cap.store() as ask:
        bridge()
        print(case, "starting", file=sys.stderr, flush=True)
        d = {
            "case": case,
            "versions": ask("versions"),
            "seed": ask("clerk", op="setup"),
        }
        d["baseline"] = ask("clerk", op="change", state=[120000, 4000, 4000, 0])
        d["initial"] = flags(ask)
        steps = d["steps"] = []

        def run(kind, tag=None, **args):
            if tag is None:
                tag = kind
            begin = ms()
            data = ask("capture", op="cron", kind=kind, **args)
            row = {
                "tag": tag,
                "begin": begin,
                "end": ms(),
                "data": data,
                "flags": flags(ask),
            }
            steps.append(row)
            return data

        due = run("schedule")["target"]
        d["due"] = due
        run("observe", "sale")
        if case == "extend":
            run("extend", target=due + 12000)
            run("observe", "changed")
        if case == "cancel":
            run("cancel")
            run("observe", "changed")
        wait(due + 5)
        if case == "same":
            run("run")
        run("observe", "boundary")
        wait(due + 1100)
        run("observe", "later")
        d["check"] = ask("clerk", op="guest", zip="63122")
        if case in ("delayed", "batch", "refresh"):
            run("run" if case == "delayed" else case)
            run("observe", "processed")
        if case != "extend":
            run("restore", target=due + 15000)
            run("observe", "again")
        d["end"] = ask("clerk", op="close")
        print(
            case,
            [
                (
                    r["tag"],
                    r["end"] - due,
                    r["flags"]["stop"],
                    r["data"].get("public", {}).get("status"),
                )
                for r in steps
            ],
            file=sys.stderr,
            flush=True,
        )
        return d


if __name__ == "__main__":
    mode = sys.argv[1]
    need(mode == "all" or mode in CASES)
    for name in CASES if mode == "all" else [mode]:
        print(json.dumps(trial(name), separators=(",", ":")), flush=True)
