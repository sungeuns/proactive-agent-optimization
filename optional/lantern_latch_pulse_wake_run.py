"""Wake four isolated local CLI processes on real pipe signals or timers."""

import io
import json
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse as p

from . import lantern_latch_pulse_continuous_run as old
from .lantern_latch_pulse_continuous_run import (
    CAPS,
    COUNT,
    PANELS,
    PHP,
    ROOT,
    SERIES,
    SKUS,
    base,
    command,
    kit,
    lab,
    need,
    now,
    prev,
    recorded,
    shop,
    sprint,
    until,
    w,
)

ARMS = ("signal", "fast", "late", "lost")
HIGH = [102000, 102000]
LOW = [99000, 98000]
SCHEDULE = {"signal": (3, 12), "fast": (4, 4), "late": (3, 12), "lost": (2, 12)}


def sources():
    return old.sources() | {
        path: base.digest((ROOT / path).read_bytes())
        for path in (
            "tools/lantern_latch_pulse_wake.py",
            "optional/lantern_latch_pulse_wake_run.py",
            "research/lantern-latch-pulse-wake-plan.ko.md",
        )
    }


def receive(proc, events, ready):
    for line in proc.stdout:
        at = now()
        item = json.loads(line)
        events.append([at, item])
        ready[len(events) - 1].set()
    need(
        proc.wait(timeout=2) == 0
        and proc.stderr.read() == b""
        and len(events) == len(ready)
    )


def finish(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=3)
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        stream.close()


def exercise(site, screen, doc):
    folder = site.dir / "kit"
    folder.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
        z.extractall(folder)
    for name in [PHP] + [f"tools/{key}.py" for key in kit.LIB]:
        need((folder / name).read_bytes() == (ROOT / name).read_bytes())
    (folder / "caps.json").write_bytes(p.encode(CAPS))
    source = folder / "shop.db"
    argv = [sys.executable, "-I", "-B", "."]
    rows = doc["rows"] = []
    arms = doc["arms"] = {}

    def publish(raw):
        reply = subprocess.run(
            [*argv, "wake", "publish", source.name, SERIES],
            input=raw,
            cwd=folder,
            check=True,
            capture_output=True,
            timeout=6,
        )
        need(not reply.stderr)
        return reply.stdout.decode("ascii")

    def export(totals, ends):
        row = {"edit": recorded(shop.edit, site, totals, ends)}
        if not rows:
            doc["approved_until"] = w.grant(site, SKUS)["until"]
        row["export"] = recorded(lambda: w.export(site, folder / PHP).decode("ascii"))
        row["publish"] = recorded(publish, row["export"][1].encode("ascii"))
        rows.append(row)
        return row["publish"][1]

    def enroll(name):
        reply = subprocess.run(
            [*argv, "watch", "start", name + ".db", source.name, SERIES, "caps.json"],
            cwd=folder,
            check=True,
            capture_output=True,
            timeout=6,
        )
        need(not reply.stderr)
        return json.loads(reply.stdout)

    need(export(HIGH, (30, 30)) == "")
    for name in ARMS:
        arms[name] = {"enroll": recorded(enroll, name), "events": []}
    procs, flags, readers = {}, {}, {}
    with ThreadPoolExecutor(len(ARMS)) as workers, ExitStack() as clean:
        for name in ARMS:
            item = arms[name]
            checks, seconds = SCHEDULE[name]
            commandline = [
                *argv,
                "wake",
                "listen",
                name + ".db",
                source.name,
                SERIES,
                "--seconds",
                str(seconds),
                "--checks",
                str(checks),
            ]
            flags[name] = [Event() for _ in range(checks)]
            item["opened"] = now()
            proc = procs[name] = subprocess.Popen(
                commandline,
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            clean.callback(finish, proc)
            readers[name] = workers.submit(receive, proc, item["events"], flags[name])
        for name in ARMS:
            need(flags[name][0].wait(3))
        until(p.importer.read(rows[0]["export"][1].encode("ascii"))["at"] + 1010)
        token = export(LOW, (7, 30))
        need(token == "!")
        for name in ARMS:
            if name == "late":
                until(rows[-1]["edit"][1]["until"][SKUS[0]] + 80)
            if name in ("signal", "late"):
                arms[name]["sent"] = now()
                procs[name].stdin.write(token.encode("ascii"))
                procs[name].stdin.flush()
            need(flags[name][1].wait(14))
            entry = old.display(
                site, screen, folder / (name + ".db"), source, "peaks", None
            )
            arms[name]["screen"] = entry
            print(name, entry["first"][1], flush=True)
        for future in readers.values():
            future.result(timeout=5)


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        base.display.desktop() as screen,
    ):
        prev.calibrate(screen)
        with lab.isolated() as site:
            data = {
                "sources": sig,
                "template": screen.templates,
                "before": command(site, COUNT),
            }
            exercise(site, screen, data)
            data["after"] = command(site, COUNT)
            need(data["after"] == data["before"] and sig == sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())
