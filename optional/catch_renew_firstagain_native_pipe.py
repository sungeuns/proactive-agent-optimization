"""Independent test of raw GET -> Cart.py -> Again.py, using only anonymous pipes."""

import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstagain_native_live as live

lab = live.lab
need = live.need


def program(folder, tool, args, payload, expected_code=0):
    result = subprocess.run(
        [sys.executable, "-B", "-S", str(folder / tool), *args],
        input=payload,
        capture_output=True,
        check=False,
        timeout=10,
        cwd=folder,
    )
    need(
        result.returncode == expected_code
        and not result.stderr
        and len(result.stdout) <= 4096
    )
    return json.loads(result.stdout, object_pairs_hook=live.agent.unique)


def trial(folder, ask):
    def call(op, **opts):
        return ask("firstinbox", op=op, **opts)

    until = call("seed", prices=[95000])["end"]
    watch = {
        "shop": live.SHOP,
        "sku": live.SKU,
        "enabled": True,
        "limit": 100000,
        "until": until,
    }

    def edit(price, fee):
        return call("joint", price=price, fee=fee, until=until, repeat=0)[0]

    result = {"versions": ask("versions"), "steps": []}

    def again(operation, input_bytes):
        return program(
            folder, "Again.py", [operation, "--db", "local.sqlite"], input_bytes
        )

    def extract(operation):
        q = call("return", slot=0)
        received = live.ms()
        start = time.monotonic_ns()
        raw = q.pop().encode()
        need(q[3] == [200])
        missing = operation == "unpublished"
        args = [
            "extract",
            "--shop",
            live.SHOP,
            "--sku",
            live.SKU,
            "--checked-ms",
            str(received),
        ]
        output = program(folder, "Cart.py", args, raw, int(missing))
        mid = time.monotonic_ns()
        if missing:
            need(output == {"action": "hold"})
            result["refused"] = True
            return None
        cart = live.adapter.extract(raw, live.SHOP, live.SKU, received, received)
        need(output == {"cart": cart})
        if operation == "register":
            output["watch"] = watch
        buf = live.encode(output)
        action = again(operation, buf)
        end = time.monotonic_ns()
        result["steps"].append(
            {
                "seq": cart["extensions"][live.agent.EXT]["rows"][-1][0],
                "operation": operation,
                "action": action["action"],
                "sourceBytes": len(raw),
                "projectedBytes": len(live.encode({"cart": cart})),
                "extractUs": (mid - start) // 1000,
                "bothUs": (end - start) // 1000,
                "total": cart["total"],
            }
        )
        return buf

    need(call("change", price=95000, fee=5000, minimum=110000) == [95000])
    call("prime", slot=0)
    extract("unpublished")
    edit(95000, 5000)
    extract("register")
    extract("check")
    edit(98000, 2000)
    extract("check")
    edit(98000, 2001)
    edit(95000, 5000)
    pending = extract("check")
    result["cancel"] = again("cancel", b"{}")
    result["after"] = again("check", pending)
    result["orders"] = call("end")[0]
    return result


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the native pipe launcher")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        lab.prepare(folder)
        bridge = folder / "store.php"
        data = bridge.read_text()
        for old, new in [
            ("$op=$input['op'];", "$op=$input['op'];" + live.edits.ACTION),
            (
                "$bytes+=strlen($body);",
                "$bytes+=strlen($body); $GLOBALS['native_response']=$body;",
            ),
            (
                "$codes,$bytes,$out,$extension];",
                "$codes,$bytes,$out,$extension,$GLOBALS['native_response']];",
            ),
        ]:
            need(data.count(old) == 1)
            data = data.replace(old, new)
        bridge.write_text(data)
        (folder / "Cart.py").write_bytes(Path(live.adapter.__file__).read_bytes())
        (folder / "Again.py").write_bytes(Path(live.agent.__file__).read_bytes())
        with (
            patch.object(lab.runtime, "HERE", folder),
            lab.runtime.store("Asia/Seoul", bytecode=True) as ask,
        ):
            return trial(folder, ask)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
