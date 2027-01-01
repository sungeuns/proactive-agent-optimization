"""Connect the timed shop and desktop to a restarted, offline OpenClaw timer and MCP client."""

import inspect
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_openclaw as host
from . import catch_renew_reconnect as earlier

run = earlier.run
need, exact, now = run.need, run.exact, run.lab.now
PLAN = run.PLAN.with_name("catch-renew-alarm-plan.ko.md")
CJS = Path(__file__).resolve().with_suffix(".cjs")
OUTPUT = run.OUTPUT.with_name("catch-renew-alarm.json")
FOLDER = earlier.ROOT / "artifacts"


def sources():
    return [
        run.live.trial.digest(p)
        for p in (
            PLAN,
            CJS,
            __file__,
            earlier.__file__,
            host.__file__,
            host.old.__file__,
            host.kit.OUT
            if host.kit.OUT.is_file()
            else earlier.ROOT / host.kit.OUT.name,
        )
    ]


def driver():
    import hashlib
    import json
    import os
    import subprocess
    import sys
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
        subprocess.run(
            ["/lab/node", "/lab/worker.cjs", role, sys.argv[1]],
            check=True,
            stdin=None if role == "run" else subprocess.DEVNULL,
            timeout=42,
        )
        assert Path("/tmp/state/state/openclaw.sqlite").is_file()
    print(json.dumps({"kind": "shutdown", "interfaces": interfaces, "sqlite": True}))


def sandbox(path, due):
    cmd = host.old.sandbox(host.kit.OUT)
    need(cmd[-3:] == ["--", "/lab/node", "/lab/worker.cjs"])
    cmd[cmd.index(host.old.WORKER)] = CJS
    cmd[cmd.index("/lab/finish.pyz")] = "/lab/reconnect.zip"
    path.write_text(inspect.getsource(driver) + "\ndriver()\n")
    return [
        *cmd[:-3],
        "--ro-bind",
        path,
        "/lab/trial.py",
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        "-S",
        "/lab/trial.py",
        str(due),
    ]


class Timer:
    def __init__(self, stack):
        self.stack = stack
        self.samples = []
        self.events = []
        self.record = {"events": self.events, "writes": []}
        self.due = None
        self.proc = None
        self.reader = self.stack.enter_context(ThreadPoolExecutor(max_workers=1))

    def cleanup(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)

    def start(self, due):
        self.due = due
        temp = self.stack.enter_context(tempfile.TemporaryDirectory())
        cmd = sandbox(Path(temp) / "trial.py", due)
        self.record["begin"] = now()
        self.proc = self.stack.enter_context(
            subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        )
        self.stack.callback(self.cleanup)

    def read(self, kind):
        line = self.reader.submit(self.proc.stdout.readline).result(timeout=15)
        if not line:
            raise RuntimeError(f"Timer exited before {kind}")
        item = json.loads(line)
        stamp = now()
        exact(item["kind"], kind)
        self.events.append([stamp, item])
        return item

    def write(self, phase):
        self.record["writes"].append([phase, now()])
        self.proc.stdin.write(
            json.dumps(
                {"phase": phase, "csv": earlier.panel(self.samples).decode()}
            ).encode()
            + b"\n"
        )
        self.proc.stdin.flush()

    def packet(self, views):
        name = ("first", "last", "reopen")[len(self.samples) - 4]
        need(views == self.samples[:3] + self.samples[-1:])
        self.write(name)
        return self.read(name)["text"].encode()

    def save(self, v):
        self.samples.append(v)
        if len(self.samples) == 2:
            self.write("early")
        return v

    def close(self):
        for kind in ("run", "audit", "shutdown"):
            self.read(kind)
        need(self.proc.wait(timeout=5) == 0 and not self.proc.stdout.read())

    def wait(self, until):
        if self.due is None:
            self.start(until + 16800)
        if until == self.due - 11000:
            self.read("book")
            self.read("resumed")
        if until == self.due - 2750:
            self.read("ready")
        if until == self.due:
            self.record["await"] = now()
            wake = self.read("wake")
            exact(wake["due"], self.due)
            return
        self.sleep(until)


def take(binary, case):
    with ExitStack() as stack:
        timer = Timer(stack)
        timer.sleep = run.wait
        observe = run.observe
        stack.enter_context(patch.object(run, "wait", timer.wait))
        stack.enter_context(
            patch.object(run, "observe", lambda *a: timer.save(observe(*a)))
        )
        stack.enter_context(patch.object(run, "packet", timer.packet))
        doc = run.take(binary, case)
        timer.close()
        return doc | {"timer": timer.record, "host_sources": sources()}


def probe():
    from . import catch_renew_delivery_review as grade

    doc = json.loads(run.OUTPUT.read_bytes())[0]
    samples = list(grade.read_views(doc).values())
    with ExitStack() as stack:
        timer = Timer(stack)
        timer.start(now() + 12500)
        for k in ("book", "resumed"):
            print(timer.read(k), flush=True)
        for item in samples[:3]:
            timer.save(item)
        for k in ("ready", "wake"):
            print(timer.read(k), flush=True)
        for item in samples[3:]:
            timer.save(item)
            rows = samples[:3] + [item]
            need(timer.packet(rows) == run.packet(rows))
        timer.close()
        print(timer.events[-3:], flush=True)


def main(args):
    if args == ["--probe"]:
        probe()
    elif args:
        need(len(args) == 2 and args[0] == "--measure" and not OUTPUT.exists())
        for case in run.CASES:
            path = FOLDER / f"renew-alarm-{case}.json"
            need(not path.exists())
            doc = take(args[1], case)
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
        from .catch_renew_alarm_review import verify

        print(verify(json.loads(OUTPUT.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])
