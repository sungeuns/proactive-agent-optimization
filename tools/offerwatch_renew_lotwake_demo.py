"""Replay one local offer change. Does not contact a store or send notifications."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT / "LotWake.pyz"
if not __package__:
    sys.path.insert(0, str(APP))

from tools.offerwatch_renew_lotwake_mcp import parse


def call(op, *args, stdin=None):
    if isinstance(stdin, dict):
        stdin = json.dumps(stdin, separators=(",", ":")).encode()
    c = subprocess.run(
        [sys.executable, "-I", "-B", "-S", str(APP), op, *args],
        input=stdin or b"",
        capture_output=True,
        timeout=10,
        check=True,
        env={},
    )
    return [json.loads(line) for line in c.stdout.splitlines()]


def emit(db, row):
    stamp = time.time_ns() // 1000000
    probes = row["probes"]
    if probes:
        probes = {**probes, "observed": stamp}
    (packet,) = call(
        "seller", str(db), stdin={**row, "observed": stamp, "probes": probes}
    )
    return packet["head"]["current"]["seq"]


def demo(choice):
    events = json.loads((ROOT / "sample.json").read_bytes())[choice]
    config = (ROOT / "profiles.json").read_bytes()
    scope = ["shop", "OW-Q", "OW-S", "local1"]
    with tempfile.TemporaryDirectory() as t:
        shop, device = str(Path(t) / "seller.db"), str(Path(t) / "reader.db")
        call("new-seller", shop, *scope)
        call("new-reader", device, "local1", "0", stdin=config)
        seq = [emit(shop, events[0])]
        (first,) = call("wait", shop, device, *scope, "0")
        seq.append(emit(shop, events[1]))
        seq.append(emit(shop, events[2]))
        end = time.time_ns() // 1000000 + 1500
        visible = call("watch", shop, device, *scope, "850", str(end), stdin=b"R")
        (again,) = call("wait", shop, device, *scope, "0")
        seq.append(emit(shop, events[3]))
        (last,) = call("wait", shop, device, *scope, "0")
        return {
            "example": choice,
            "seq": seq,
            "first": first["result"]["inbox"],
            "offline": 2,
            "display": visible,
            "retryChanged": again["result"]["changed"],
            "withdrawn": last["result"]["withdrawn"],
            "external": 0,
        }


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "demo":
            out = demo(sys.argv[2])
        elif len(sys.argv) == 4 and sys.argv[1] == "emit":
            with open(sys.argv[3], "rb") as f:
                raw = f.read(65537)
            if len(raw) > 65536:
                raise ValueError()
            out = {"seq": emit(sys.argv[2], parse(raw))}
        else:
            raise ValueError()
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        subprocess.SubprocessError,
    ):
        sys.exit("hold")
