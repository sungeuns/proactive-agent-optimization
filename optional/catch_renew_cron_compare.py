"""Install one of two collectors in a fresh, isolated store. No original file edits."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_cron_live as lab

cap = lab.cap
OBSERVER = Path(__file__).with_name("catch_renew_cron_observer.php")
EXTRA = ("future", "formula", "unseen")


def control(name):
    with cap.store() as ask:
        lab.bridge()
        folder = cap.runtime.HERE
        file = folder / "capture.php"
        marker = "ow_reply(cap_input($input));"
        (folder / "future.php").write_bytes(
            OBSERVER.with_name("catch_renew_cron_future.php").read_bytes()
        )
        file.write_text(
            file.read_text().replace(
                marker,
                "if ($input['op']==='future') require __DIR__.'/future.php';\n"
                + marker,
            )
        )
        d = {
            "case": name,
            "versions": ask("versions"),
            "seed": ask("clerk", op="setup"),
        }
        d["baseline"] = ask("clerk", op="change", state=[120000, 4000, 4000, 0])
        d["initial"] = lab.flags(ask)

        def control_read(kind, **kw):
            result = ask("capture", op="cron", kind=kind, **kw)
            return {"data": result, "flags": lab.flags(ask)}

        if name == "future":
            d["schedule"] = ask("capture", op="future")
            due = d["schedule"]["start"]
            d["before"] = control_read("observe")
            lab.wait(due + 5)
            d["boundary"] = control_read("observe")
            lab.wait(due + 1100)
            d["after"] = control_read("observe")
        elif name == "formula":
            d["formula"] = ask(
                "clerk",
                op="change",
                state=[96000, 4000, 4000, 0],
                unsupported="formula",
            )
            d["after"] = control_read("observe")
        else:
            lab.need(name == "unseen")
            d["schedule"] = control_read("schedule")
            due = d["schedule"]["data"]["target"]
            d["before"] = control_read("observe")
            lab.wait(due + 1100)
            d["check"] = ask("clerk", op="guest", zip="63122")
            d["restore"] = control_read("restore", target=due + 15000)
            d["after"] = control_read("observe")
        d["end"] = ask("clerk", op="close")
        return d


if __name__ == "__main__":
    target = sys.argv[1]
    lab.need(target in ("all", "main", "extra", *lab.CASES, *EXTRA))
    for probe in [True, False]:
        names = (*lab.CASES, *EXTRA) if probe else EXTRA
        with patch.object(cap, "PLUGIN", OBSERVER if probe else cap.PLUGIN):
            for name in names:
                if not (
                    target in (name, "all")
                    or target == "main"
                    and name in lab.CASES
                    or target == "extra"
                    and name in EXTRA
                ):
                    continue
                print(
                    "probe" if probe else "baseline", name, file=sys.stderr, flush=True
                )
                trial = lab.trial(name) if name in lab.CASES else control(name)
                print(
                    json.dumps(
                        {"probe": probe, "record": trial}, separators=(",", ":")
                    ),
                    flush=True,
                )
