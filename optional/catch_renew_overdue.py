"""Keep an overdue control job through the end and revise its authorized pair once."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_alarm as lab

run, need, exact, now = lab.run, lab.need, lab.exact, lab.now
PLAN = run.PLAN.with_name("catch-renew-overdue-plan.ko.md")
CJS = Path(__file__).resolve().with_suffix(".cjs")
POLICY = CJS.with_name("catch_renew_reschedule.cjs")
OUTPUT = run.OUTPUT.with_name("catch-renew-overdue.json")
FOLDER = lab.FOLDER
PARENT = lab.sandbox
ORIGINAL = lab.sources


def pins():
    return [run.live.trial.digest(p) for p in (PLAN, CJS, POLICY, __file__)]


def sources():
    return pins() + ORIGINAL()


def driver():
    import hashlib
    import json
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    os.umask(0o077)
    assert os.environ["HOME"] == "/tmp/home" and Path.cwd() == Path("/tmp/workspace")
    assert all(
        not Path(k).exists() for k in ("/home", "/tmp/state", "/tmp/config.json")
    )
    interfaces = [
        s.split(":")[0].strip()
        for s in Path("/proc/net/dev").read_text().splitlines()[2:]
    ]
    assert interfaces == ["lo"]
    assert (
        hashlib.sha256(Path("/lab/reconnect.zip").read_bytes()).hexdigest()
        == "59f556da4c0033c67d4af6f716fce3b36e832d6a357c6d23c85ad1f994b6f424"
    )
    for role in ("book", "run", "audit"):
        if role == "run":
            time.sleep(max(0, (int(sys.argv[1]) - 7200) / 1000 - time.time()))
        subprocess.run(
            ["/lab/node", "/lab/worker.cjs", role, sys.argv[1]],
            check=True,
            stdin=None if role == "run" else subprocess.DEVNULL,
            timeout=42,
        )
        assert Path("/tmp/state/state/openclaw.sqlite").is_file()
    print(json.dumps({"kind": "shutdown", "interfaces": interfaces, "sqlite": True}))


def sandbox(path, due):
    import inspect

    cmd = PARENT(path, due)
    cmd[cmd.index(lab.CJS)] = CJS
    path.write_text(inspect.getsource(driver) + "\ndriver()\n")
    i = cmd.index("--")
    return [*cmd[:i], "--ro-bind", POLICY, "/lab/reschedule.cjs", *cmd[i:]]


class Delayed(lab.Timer):
    def wait(self, until):
        if self.due is None:
            self.start(until + 16800)
        if until == self.due - 11000:
            self.read("book")
        if until == self.due:
            self.read("resumed")
            self.read("ready")
            self.record["await"] = now()
            wake = self.read("wake")
            exact(wake["due"], self.due)
            return
        self.sleep(until)

    def close(self):
        self.read("expired")
        super().close()


def main(args):
    if args == ["--probe"]:
        lab.probe()
    elif args:
        need(len(args) == 2 and args[0] == "--measure" and not OUTPUT.exists())
        for case in ("A", "B"):
            path = FOLDER / f"renew-overdue-{case}.json"
            need(not path.exists())
            doc = lab.take(args[1], case)
            with path.open("xb") as f:
                f.write(run.w.encode(doc).encode())
            print(
                case,
                doc["completed"],
                doc["timer"]["events"][3],
                doc["armed_ms"] - doc["t"],
                flush=True,
            )
    else:
        from .catch_renew_overdue_review import verify

        print(verify(json.loads(OUTPUT.read_bytes())))


if __name__ == "__main__":
    with (
        patch.object(lab, "Timer", Delayed),
        patch.object(lab, "sandbox", sandbox),
        patch.object(lab, "sources", sources),
    ):
        main(sys.argv[1:])
