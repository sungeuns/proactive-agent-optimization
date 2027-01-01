"""Run the public three-process example with synthetic edits in an isolated shop."""

import json
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path
from select import select

from . import lantern_flash_kit as kit
from .lantern_route_pipe import COUNT, SLOTS, command, expect, lab, now, stop, wrapper


def measure():
    expect("release bytes", kit.KIT.read_bytes() == kit.build()[1], True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        lab.isolated() as site,
        ExitStack() as stack,
    ):
        out = Path(tmp).resolve()
        with zipfile.ZipFile(kit.KIT) as bundle:
            bundle.extractall(out)
        cwd = out / kit.NAME
        private = out / "agent.db"
        wp, marks = wrapper(site)

        def cli(name, *args):
            return [
                sys.executable,
                "-I",
                "-B",
                cwd / "tools" / ("lantern_" + name + ".py"),
                *args,
            ]

        def account(op, body):
            r = subprocess.run(
                cli("flash", op, private, "demo"),
                input=json.dumps(body).encode(),
                env={},
                capture_output=True,
                check=True,
                timeout=4,
            )
            return json.loads(r.stdout)

        def start(argv, source=None):
            proc = subprocess.Popen(
                argv,
                cwd=site.site,
                env=site.env if not source else {},
                stdin=source or subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                bufsize=0,
            )
            stack.callback(stop, proc)
            if source:
                source.close()
            return proc

        first = {"series": "ShopTrial", "sku": "LOC01", "item": 10, "seq": 1}
        expect(
            "registration",
            account("init", first | {"watches": SLOTS}),
            {"seq": 1, "active": 2},
        )
        before = command(site, COUNT)
        lab.edit(site, lab.SCHEDULE[0])
        origin = start(cli("route", "publish", site.dir, "10", "LOC01", "--wp", wp))
        publisher = start(
            cli("flash_publish", "listen", site.dir, "--repeat-ms", "400"),
            origin.stdout,
        )
        reader = start(cli("flash_watch", site.dir, private, "demo"), publisher.stdout)
        end = time.monotonic() + 12
        while not (site.dir / "flash.sqlite").exists():
            if time.monotonic() > end or any(
                p.poll() is not None for p in (origin, publisher, reader)
            ):
                raise RuntimeError("No initial publication")
            time.sleep(0.025)
        head = subprocess.check_output(
            cli("flash_publish", "head", site.dir), env={}, timeout=3
        )
        expect("initial head", json.loads(head), first)
        rows = []
        for seq, slot in ((2, "b"), (3, "a"), (4, "b")):
            lab.edit(site, lab.SCHEDULE[seq - 1])
            if not select([reader.stdout], [], [], 12)[0]:
                raise TimeoutError("Missing watch output")
            data = json.loads(reader.stdout.readline(4096))
            (hit,) = data["ready"]
            stamp = hit.pop("use_before_ms")
            expect("fresh", now() < stamp <= now() + 2000, True)
            expect(
                "matching address",
                data,
                {
                    "seq": seq,
                    "ready": [{"sku": "LOC01", "slot": slot, "sample_krw": 100000}],
                },
            )
            # The retry arrives before this acknowledgment. It must not add a second output.
            expect("duplicate", select([reader.stdout], [], [], 0.52)[0], [])
            expect(
                "complete",
                account("ack", {"seq": seq, "slots": [slot]}),
                {"seq": seq, "removed": 1},
            )
            rows.append(data)
        expect("withdraw", account("withdraw", {"slot": "b"}), {"withdrawn": 1})
        for i in (4, 5):
            lab.edit(site, lab.SCHEDULE[i])
            end = time.monotonic() + 8
            while True:
                data = json.loads(
                    subprocess.check_output(
                        cli("flash_publish", "head", site.dir), env={}, timeout=2
                    )
                )
                if data["seq"] == i + 1:
                    break
                if time.monotonic() >= end:
                    raise TimeoutError("Missing seller update")
                time.sleep(0.1)
        expect("withdrawal silence", select([reader.stdout], [], [], 0.56)[0], [])
        origin.send_signal(signal.SIGINT)
        for proc in (origin, publisher, reader):
            expect("successful exit", proc.wait(timeout=8), 0)
        expect("extra output", reader.stdout.read(), b"")
        calls = [v for v in marks.read_text().splitlines() if v != "read"]
        expect("samples", calls, ["63122", "04524", "63122", "63120"])
        expect("no new sessions or orders", command(site, COUNT), before)
        print("three processes", rows, calls, before)


if __name__ == "__main__":
    measure()
