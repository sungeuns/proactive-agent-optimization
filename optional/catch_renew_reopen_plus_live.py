"""Follow up the observed information loss in the late publication condition."""

import hashlib
import json
import os
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from . import catch_renew_reopen_live as lab
from . import catch_renew_reopen_plus_app as build

r = lab.r


def run():
    r.display.private()
    os.umask(0o077)
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        exe = home / build.APP.name
        exe.write_bytes(build.package())
        ask = stack.enter_context(r.store())
        doc = {
            "versions": ask("versions"),
            "app": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "initial": ask("clerk", op="setup"),
            "cases": [],
        }
        screens = [stack.enter_context(r.nd.desktop()) for _ in lab.plan.MODES]
        for s in screens:
            s.pause(False)
            ref = r.display.notify(s.notify, 1, 99000, "TEST")
            time.sleep(0.15)
            s.close(ref)
        time.sleep(0.2)
        head = 0
        for i, scene in enumerate(("late", "missing", "silent", "late")):
            c = lab.trial(ask, exe, home, screens, head, i, scene)
            head += len(c["steps"])
            doc["cases"].append(c)
            (r.OUT / f"{i}.json").write_text(json.dumps(c))
        doc["end"] = ask("clerk", op="close")
        (r.OUT / "trial.json").write_text(json.dumps(doc))
        print("OK", flush=True)


if __name__ == "__main__":
    run()
