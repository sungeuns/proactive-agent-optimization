"""Isolated local relay, deliberate first or double loss and a real virtual screen."""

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

from . import lantern_latch_pulse_wake_run as parent
from .lantern_latch_pulse_wake_run import (
    COUNT,
    HIGH,
    LOW,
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
    old,
    prev,
    recorded,
    shop,
    sprint,
    until,
    w,
)

CAPS = (100000, 100000, 100000, 100000, 103000, 90000, 100000)
MODES = {"retry": (range(1, 7), 3, 4), "once": ((7,), 0, 3)}


def sources():
    return parent.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "tools/lantern_latch_pulse_relay.py",
            "optional/lantern_latch_pulse_relay_run.py",
            "research/lantern-latch-pulse-relay-plan.ko.md",
        )
    }


def exercise(site, screen, doc):
    folder = site.dir / "relay"
    folder.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
        z.extractall(folder)
        doc["package"] = {
            k: base.digest(z.read(k))
            for k in z.namelist()
            if k.endswith((".php", ".py"))
        }
    source = folder / "shop.db"
    argv = [sys.executable, "-I", "-B", "."]
    rows = doc["rows"] = []
    logs = doc["logs"] = {}
    views = doc["views"] = {}

    def call(*args, raw=b""):
        result = subprocess.run(
            [*argv, *args],
            cwd=folder,
            capture_output=True,
            input=raw,
            check=True,
            timeout=6,
        )
        need(not result.stderr)
        return result.stdout.decode("ascii")

    def publish(raw):
        return call("wake", "publish", source.name, SERIES, raw=raw)

    def edit(prices, seconds):
        row = {"edit": recorded(shop.edit, site, prices, seconds)}
        if not rows:
            doc["approved_until"] = w.grant(site, SKUS)["until"]
        row["export"] = recorded(lambda: w.export(site, folder / PHP).decode("ascii"))
        row["publish"] = recorded(publish, row["export"][1].encode("ascii"))
        rows.append(row)
        return row["publish"][1]

    def database(i):
        return f"private-{i}.db"

    def start(i, cap):
        (folder / "limits.json").write_bytes(p.encode(dict.fromkeys(SKUS, cap)))
        return json.loads(
            call("watch", "start", database(i), source.name, SERIES, "limits.json")
        )

    def show(i):
        views[str(i)] = old.display(
            site, screen, folder / database(i), source, "peaks", None
        )
        print(i, views[str(i)]["first"][1], flush=True)

    need(edit(HIGH, (30, 30)) == "")
    doc["enroll"] = [[cap, recorded(start, i, cap)] for i, cap in enumerate(CAPS, 1)]
    procs, flags, readers = {}, {}, {}
    with ThreadPoolExecutor(2) as pool, ExitStack() as cleanup:
        for label, (slots, retry, count) in MODES.items():
            commandline = [
                *argv,
                "relay",
                "listen",
                source.name,
                SERIES,
                *(database(i) for i in slots),
                "--seconds",
                "12",
                "--timers",
                "1",
                "--retry",
                str(retry),
            ]
            flags[label] = [Event() for _ in range(count)]
            logs[label] = {"opened": now(), "events": []}
            proc = procs[label] = subprocess.Popen(
                commandline,
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            cleanup.callback(parent.finish, proc)
            readers[label] = pool.submit(
                parent.receive, proc, logs[label]["events"], flags[label]
            )
        for label in MODES:
            need(flags[label][0].wait(3))
        until(p.importer.read(rows[0]["export"][1].encode("ascii"))["at"] + 1010)
        token = edit(LOW, (7, 30))
        need(token == "!")
        for label, proc in procs.items():
            logs[label]["sent"] = now()
            proc.stdin.write(token.encode("ascii"))
            proc.stdin.close()
        for label in MODES:
            need(flags[label][1].wait(2))
        need(logs["retry"]["events"][1][1]["slots"] == [1, 2, 3, 4])
        need(logs["once"]["events"][1][1]["slots"] == [1])
        doc["withdraw"] = recorded(
            lambda: json.loads(call("watch", "withdraw", database(3)))
        )
        show(1)
        need(flags["retry"][2].wait(5))
        need(logs["retry"]["events"][2][1]["slots"] == [2, 4])
        show(2)
        for future in readers.values():
            future.result(timeout=14)
        need(logs["retry"]["events"][-1][1]["slots"] == [4])
        need(logs["once"]["events"][-1][1]["slots"] == [1])
        show(4)
        show(7)
    doc["final"] = recorded(
        lambda: json.loads(
            call(
                "relay",
                "collect",
                source.name,
                SERIES,
                *(database(i) for i in range(1, 8)),
            )
        )
    )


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
