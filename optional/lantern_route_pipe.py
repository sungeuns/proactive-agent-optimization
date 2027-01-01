"""Run the Route ZIP publisher and private watcher in one disposable local shop."""

import json
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from select import select

from . import lantern_route_shop as lab
from .lantern_guest_run import COUNT, command, now

KIT = lab.ROOT / "artifacts/OfferWatch-Route.zip"
FILES = (
    "lantern_route.py",
    "lantern_route.php",
    "lantern_route_cart.php",
    "lantern_tap.py",
    "lantern_peak.py",
    "lantern_bell.py",
    "lantern_tag_local.py",
)
SLOTS = [
    {"slot": "a", "code": "04524", "cap": 100000},
    {"slot": "b", "code": "63122", "cap": 100000},
]


def expect(label, got, want):
    if got != want:
        raise AssertionError(f"{label} expected {want!r}, got {got!r}")


def unpack(root):
    if not KIT.is_file() or KIT.resolve() != KIT:
        raise ValueError("Build OfferWatch-Route.zip first")
    with zipfile.ZipFile(KIT) as z:
        expect("archive CRC", z.testzip(), None)
        plugin = "OfferWatch-Route/offerwatch-tag-0.5.0.zip"
        expect("plugin count", z.namelist().count(plugin), 1)
        if z.read(plugin) != lab.plugin.package():
            raise AssertionError("Guest lab and Route ZIP plugins differ")
        for name in FILES:
            member = f"OfferWatch-Route/tools/{name}"
            expect(member, z.namelist().count(member), 1)
            if z.read(member) != (lab.ROOT / "tools" / name).read_bytes():
                raise AssertionError(f"Rebuild the Route ZIP before testing {name}")
            z.extract(member, root)
    return root / "OfferWatch-Route/tools/lantern_route.py"


def wrapper(site):
    # Wait for the first WP-CLI read at restart, not just for a bound socket.
    # This avoids racing the next edit against an in-progress initial read.
    script = site.root / "wp"
    marks = site.root / "route-reads"
    with script.open("x") as f:
        f.write(
            "#!/bin/sh\nset -eu\n"
            + shlex.join([*map(str, site.php), str(lab.wp.PHAR)])
            + ' "$@"\n'
            + 'case "$4" in\n'
            + "  */lantern_route.php) echo read ;;\n"
            + '  */lantern_route_cart.php) echo "$7" ;;\n'
            + "  *) exit 2 ;;\n"
            + f"esac >> {shlex.quote(str(marks))}\n"
        )
    script.chmod(0o700)
    return script, marks


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
    if proc.stdout:
        proc.stdout.close()


@contextmanager
def pipeline(site, root, seller, watcher, marks):
    socket = site.dir / "tap.sock"
    expect("initial socket", socket.exists(), False)
    prior = marks.stat().st_size if marks.exists() else 0
    pub = subprocess.Popen(
        seller,
        cwd=site.site,
        env=site.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    )
    try:
        reader = subprocess.Popen(
            watcher, cwd=root, env={}, stdin=pub.stdout, stdout=subprocess.PIPE
        )
        pub.stdout.close()
        try:
            end = time.monotonic() + 16
            while not (
                socket.is_socket() and marks.exists() and marks.stat().st_size > prior
            ):
                if pub.poll() is not None or reader.poll() is not None:
                    raise RuntimeError("Route CLI exited during the initial read")
                if time.monotonic() >= end:
                    raise TimeoutError(
                        "Route publisher did not finish its initial read"
                    )
                time.sleep(0.03)
            if prior and select([reader.stdout], [], [], 0.25)[0]:
                raise AssertionError("Unexpected output on unchanged restart")
            yield reader.stdout
            pub.send_signal(signal.SIGINT)
            expect("publisher exit", pub.wait(timeout=14), 0)
            expect("watch exit", reader.wait(timeout=6), 0)
            expect("unexpected extra packet", reader.stdout.read(), b"")
        finally:
            stop(reader)
    finally:
        stop(pub)
    expect("released socket", socket.exists(), False)


def measure():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        cli = [sys.executable, "-I", "-B", unpack(root)]
        device = root / "device.db"

        def account(op, *args, data=None):
            r = subprocess.run(
                [*cli, op, device, "demo", *args],
                cwd=root,
                env={},
                input=json.dumps(data).encode() if data else b"",
                capture_output=True,
                check=False,
                timeout=8,
            )
            expect(op, (r.returncode, r.stdout, r.stderr), (0, b"", b""))

        account("init", "ShopTrial", "10", "LOC01")
        account("add", data=SLOTS)
        expect("private device permissions", device.stat().st_mode & 0o077, 0)
        rows = []

        def receive(stream, seq, slot=None):
            if not select([stream], [], [], 18)[0]:
                raise TimeoutError(f"Missing Route response for sequence {seq}")
            line = stream.readline(4096)
            if not line.endswith(b"\n"):
                raise AssertionError(
                    f"Missing or incomplete response for sequence {seq}"
                )
            row = json.loads(line)
            ready = []
            if slot:
                for item in row["ready"]:
                    expiry = item.pop("use_before_ms")
                    if type(expiry) is not int or not now() < expiry <= now() + 2000:
                        raise AssertionError(f"Expired guest sample at sequence {seq}")
                ready.append({"slot": slot, "sku": "LOC01", "sample_krw": 100000})
            expect("watch", row, {"seq": seq, "duplicate": False, "ready": ready})
            rows.append(row)

        with lab.isolated() as site:
            before = command(site, COUNT)
            wp, marks = wrapper(site)
            seller = [*cli, "publish", site.dir, "10", "LOC01", "--wp", wp]
            watcher = [*cli, "watch", device, "demo"]
            lab.edit(site, lab.SCHEDULE[0])
            with pipeline(site, root, seller, watcher, marks) as stream:
                receive(stream, 1)
                lab.edit(site, lab.SCHEDULE[1])
                receive(stream, 2, "b")
            with pipeline(site, root, seller, watcher, marks) as stream:
                for i, slot in enumerate(("a", "b", None, None), start=2):
                    if i == 5:
                        account("withdraw", "b")
                    lab.edit(site, lab.SCHEDULE[i])
                    receive(stream, i + 1, slot)
            calls = [s for s in marks.read_text().splitlines() if s != "read"]
            # A new public range sample is still made after b withdraws.
            expect("public samples", calls, ["63122", "04524", "63122", "63120"])
            after = command(site, COUNT)
            expect("orders", after["orders"], 0)
            expect("residual sessions", after, before)
            return {"rows": rows, "samples": calls, "before": before, "after": after}


if __name__ == "__main__":
    data = measure()
    print(KIT.name, [[r["slot"] for r in row["ready"]] for row in data["rows"]])
    print("public samples", data["samples"], "remaining", data["after"])
