"""Measure the incremental query cost of the merchant's independent fee observation."""

import json
import socket
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstrelay_native_live as lab

ROOT, need, runtime = lab.ROOT, lab.need, lab.live.runtime
PLAN = ROOT / "research/catch-renew-firstrelay-native-fee-plan.ko.md"
RUNNER = lab.HERE / "catch_renew_firstrelay_native_fee_run.sh"
CODE = """
if ($op==='relay_policy') {
    $base=$wpdb->num_queries;
    $charge=relay_fee();
    ow_reply([$charge,$base,$wpdb->num_queries-$base]);
}
"""


def pins():
    return lab.pins() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (Path(__file__), PLAN, RUNNER)
    }


def run(ask):
    version = ask("versions")
    ask("firstinbox", op="relay_init")
    edits = []
    for kind in ("quiet", "feeUp", "feeDown"):
        writes = ask("firstinbox", op="relay_mutate", kind=kind)
        reads = ask("firstinbox", op="relay_policy")
        edits.append([writes, reads])
    return {"version": version, "checks": edits, "orders": ask("firstinbox", op="end")}


if __name__ == "__main__":
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    need(len(sys.argv) == 2 and sys.argv[1] in ("UTC", "Asia/Seoul"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        lab.setup(folder)
        helper = folder / "relay.php"
        helper.write_text(helper.read_text() + CODE)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(sys.argv[1], bytecode=True) as ask,
        ):
            result = run(ask)
        print(json.dumps({"sources": pins(), "store": result}, separators=(",", ":")))
