"""Measure the default CSV, Merchant API adapter and public prices on isolated stores."""

import json
import socket
import tempfile
import time
import zipfile
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "catch_renew_connect_native.php"
PLAN = ROOT / "research/catch-renew-connect-native-plan.ko.md"
RUNNER = HERE / "catch_renew_connect_native_run.sh"
GLA = ROOT / "artifacts/google-listings-and-ads.3.14.0.zip"
PIN = "45760235aae84dfbc37cd82858c7678f339cf954cb84fc3389f32062888f74de"
ZONES = ("Asia/Seoul", "UTC", "America/New_York")
ORIGINAL = runtime.unpack
FIRES = {0: [0, 5, 7, 8, 9], 2: [1], 4: [2, 4]}
FOLD = int(datetime.fromisoformat("2032-11-07T05:12:03+00:00").timestamp())
CREATED = int(datetime.fromisoformat("2020-01-12T09:17:23+00:00").timestamp())


def need(x):
    if not x:
        raise ValueError("Missing native evidence")


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in [
            FIXTURE,
            PLAN,
            RUNNER,
            Path(__file__),
            Path(runtime.__file__),
            HERE / "woo/bootstrap.php",
        ]
    }


def unpack(dest):
    ORIGINAL(dest)
    with zipfile.ZipFile(GLA) as z:
        need(
            all(
                name.startswith("google-listings-and-ads/")
                and ".." not in Path(name).parts
                for name in z.namelist()
            )
        )
        z.extractall(dest)


def fixed(kind):
    rows = [[90000, FOLD + i * 17, FOLD + i * 17 + 5, True] for i in range(10)]
    if kind == "move":
        for r in rows:
            r[1] += 3600
            r[2] += 3600
    if kind in ("open", "explicit"):
        rows[0][2] = None if kind == "open" else FOLD + 86400
        rows[1][1] = None if kind == "open" else CREATED
    return rows


def program(t, changed):
    rows = [[90000, t, t + 5, True] for _ in range(10)]
    rows[4 if changed else 5][1:3] = [t + 4, t + 9]
    if changed:
        rows[6] = [None, None, None, True]
        rows[7][0] = 102000
        rows[8][-1] = False
    return rows


def store(zone):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bootstrap.php").write_bytes((HERE / "woo/bootstrap.php").read_bytes())
        (root / "native_feed.php").write_bytes(FIXTURE.read_bytes())
        with (
            patch.object(runtime, "HERE", root),
            patch.object(runtime, "unpack", unpack),
            runtime.store(zone, bytecode=True) as run,
        ):

            def call(op, **kwargs):
                return run("native_feed", op=op, **kwargs)

            version = run("versions")
            ids = call("seed")

            def change(rows):
                saved = call("write", rows=rows)
                return {"saved": saved[0], **call("read")}

            sets = {
                name: change(fixed(name))
                for name in ["old", "move", "open", "explicit"]
            }
            start = int(time.time()) + 6
            sets["initial"] = change(program(start, False))
            sets["revised"] = change(program(start, True))
            visits = []
            for offset in range(-1, 10):
                time.sleep(max(0, start + offset + 0.07 - time.time()))
                row = call("probe", fire=FIRES.get(offset, []))
                need(
                    0
                    <= row["start"] - (start + offset) * 1000
                    <= row["end"] - (start + offset) * 1000
                    < 1000
                )
                visits.append(row)
            return {
                "version": version,
                "ids": ids,
                "sets": sets,
                "start": start,
                "visits": visits,
            }


def measure():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    need(sha256(GLA.read_bytes()).hexdigest() == PIN)
    result = {
        "sources": sources(),
        "google": PIN,
        "stores": [store(zone) for zone in ZONES],
    }
    need(result["sources"] == sources())
    return result


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2, ensure_ascii=False))
