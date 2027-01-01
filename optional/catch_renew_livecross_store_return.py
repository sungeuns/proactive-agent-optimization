"""Independent extension: an equal final cart after an intervening cancellation."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_livecross_store_capture as cap
from . import catch_renew_livecross_store_live as lab

OUT = cap.ROOT / "results/measured/catch-renew-livecross-store-return.json"
ZONE = "04524"
SEQUENCE = {
    "unchanged": ["same"],
    "sibling": ["other"],
    "cheaper": ["lower"],
    "fee": ["fee"],
    "held": ["held"],
    "swap": ["swap"],
    "ended": ["high"],
    "again": ["high", "same"],
    "release": ["held", "same"],
    "restored": ["swap", "same"],
    "freight": ["freight", "same"],
}


def terms(step):
    return (
        {
            "OW-Q": {"high": 97000, "lower": 95000}.get(step, 96000),
            "OW-S": 94000 if step == "other" else 97000,
        },
        step if step in ("fee", "held", "swap", "freight") else "plain",
    )


def sources():
    names = (
        "optional/catch_renew_livecross_store_return.py",
        "research/catch-renew-livecross-store-return-plan.ko.md",
    )
    return {
        **cap.sources(),
        **{k: sha256((cap.ROOT / k).read_bytes()).hexdigest() for k in names},
    }


def run():
    if (
        sys.argv[1:] != ["--lab"]
        or lab.HERE != Path("/lab/optional")
        or Path("/home").exists()
        or Path("/run/user").exists()
        or socket.if_nameindex() != [(1, "lo")]
    ):
        raise ValueError("Requires private shop")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        lab.prepare(home)
        with (
            patch.object(lab.runtime, "HERE", home),
            lab.runtime.store(bytecode=True) as ask,
        ):

            def call(op, **args):
                start = lab.clock()
                result = ask("livecross", op=op, **args)
                return {"start": start, "end": lab.clock(), "data": result}

            version = ask("versions")
            setup = call("setup", reverse=False)
            trials = {}
            for name, extra in SEQUENCE.items():
                rows = []
                for step in ("high", "same", *extra):
                    units, flag = terms(step)
                    change = call("publish", units=units, flag=flag)
                    read = call("read")
                    cart = call("cart", zone=ZONE, sku="OW-Q")
                    rows.append({"change": change, "read": read, "cart": cart})
                trials[name] = rows
                print(name, flush=True, file=sys.stderr)
            print(
                json.dumps(
                    {
                        "versions": version,
                        "setup": setup,
                        "trials": trials,
                        "end": call("close"),
                    }
                )
            )


def measure():
    script = (cap.ROOT / cap.SCRIPT).read_text()
    old = "optional.catch_renew_crossing_woo_live"
    if script.count(old) != 1:
        raise ValueError("Unknown isolation command")
    before = sources()
    args = [
        "/bin/sh",
        "-c",
        script.replace(old, "optional.catch_renew_livecross_store_return"),
        cap.SCRIPT,
        "--lab",
    ]
    result = json.loads(
        subprocess.check_output(
            args,
            cwd=cap.ROOT,
            env={"PATH": "/usr/bin:/bin"},
            timeout=220,
            stdin=subprocess.DEVNULL,
        )
    )
    if sources() != before:
        raise RuntimeError("Source change")
    return {"sources": before, "session": result}


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"] and not OUT.exists():
        raw = (json.dumps(measure(), separators=(",", ":")) + "\n").encode()
        with OUT.open("xb") as f:
            f.write(raw)
        print(sha256(raw).hexdigest())
    else:
        run()
