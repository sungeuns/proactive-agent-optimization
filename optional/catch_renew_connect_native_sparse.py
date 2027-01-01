"""Independent sparse Store API run. Wake only from the two native exports."""

import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from . import catch_renew_connect_native as native
from . import catch_renew_connect_native_live as lab

PLAN = lab.ROOT / "research/catch-renew-connect-native-sparse-plan.ko.md"


def sources():
    return {
        **lab.sources(),
        **{
            str(p.relative_to(lab.ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in [Path(__file__), Path(__file__).with_suffix(".sh"), PLAN]
        },
    }


def latest(t):
    rows = lab.program(t, True)
    rows[5] = [None, None, None, True]
    rows[3][0] = 109000
    rows[9][-1] = False
    rows[6] = [85000, t + 2, t + 7, True]
    return rows


def wake(snapshot, zone):
    joined = [
        native.pair(row, gla, ZoneInfo(zone))
        for row, gla in zip(native.csv_rows(snapshot), snapshot["gla"], strict=True)
    ]
    return sorted({r[1] for r in joined if native.eligible(r)})


def sparse(zone):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bootstrap.php").write_bytes(
            (lab.HERE / "woo/bootstrap.php").read_bytes()
        )
        (root / "native_feed.php").write_bytes(lab.FIXTURE.read_bytes())
        with (
            patch.object(lab.runtime, "HERE", root),
            patch.object(lab.runtime, "unpack", lab.unpack),
            lab.runtime.store(zone, bytecode=True) as run,
        ):

            def call(op, **params):
                return run("native_feed", op=op, **params)

            version = run("versions")
            ids = call("seed")
            t = int(time.time()) + 6
            call("write", rows=lab.program(t, True))
            snapshot = call("read")
            due = wake(snapshot, zone)
            lab.need(
                len(due) == 2 and all(0 < stamp - time.time() < 12 for stamp in due)
            )
            saved = call("write", rows=latest(t))[0]
            reference = call("read")
            lab.need(reference["end"] < due[0] * 1000)
            visits = []
            for stamp in due:
                time.sleep(max(0, stamp + 0.07 - time.time()))
                visit = call("probe", fire=[])
                lab.need(
                    stamp * 1000 <= visit["start"] <= visit["end"] < (stamp + 1) * 1000
                )
                visits.append(visit)
            return {
                "version": version,
                "ids": ids,
                "start": t,
                "snapshot": snapshot,
                "saved": saved,
                "reference": reference,
                "due": due,
                "visits": visits,
            }


def measure():
    lab.need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    lab.need(sha256(lab.GLA.read_bytes()).hexdigest() == lab.PIN)
    data = {"sources": sources(), "stores": [sparse(zone) for zone in lab.ZONES]}
    lab.need(data["sources"] == sources())
    return data


if __name__ == "__main__":
    print(json.dumps(measure(), ensure_ascii=False, indent=2))
