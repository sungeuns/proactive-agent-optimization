"""One 128-SKU store. Cost and blast radius of a single hidden SKU."""

import json
import socket
import sys
import tempfile
import time
from pathlib import Path

from . import catch_renew_shelfstart_batch_live as small

panel = small.panel
need = panel.need


def partition(home, call, size, hidden):
    rows = []
    start = time.perf_counter_ns()
    for i in range(128 // size):
        allow = home / f"approved-{size}-{i}.csv"
        series = home / f"series-{size}-{i}"
        if hidden and i == 128 // size - 1:
            began = time.perf_counter_ns()
            proc = call("eval-file", small.PHP, allow, "2")
            need(
                proc.returncode == 1
                and not proc.stdout
                and b"Batch: hold" in proc.stderr
            )
            row = {
                "kind": "hold",
                "ns": time.perf_counter_ns() - began,
                "sizes": [0],
                "samples": [],
            }
            packet = proc.stdout
        else:
            row, packet = small.load(call, allow, size, 1 + int(hidden), "shared")
        began = time.perf_counter_ns()
        pub = small.run_python(
            small.COLLECT, "next" if hidden else "start", allow, series, raw=packet
        )
        row["save_ns"] = time.perf_counter_ns() - began
        read = (series / "current.csv").read_bytes()
        row["saved"] = len(read)
        row["status"] = pub.returncode
        if row["kind"] == "hold":
            need(pub.returncode == 2 and read == b"hold\n")
        else:
            need(pub.returncode == 0 and len(read) == int(pub.stdout))
        rows.append(row)
    result = {
        "size": size,
        "rows": rows,
        "end": panel.now(),
        "ns": time.perf_counter_ns() - start,
    }
    print(
        size,
        "hidden" if hidden else "normal",
        round(result["ns"] / 1e6),
        "ms",
        file=sys.stderr,
        flush=True,
    )
    return result


def run(home):
    with small.prior.store(home) as (ask, call):
        small.fixture(home)
        src = home / "clerk.php"
        src.write_text(
            src.read_text()
            .replace("range(1,15)", "range(1,127)")
            .replace("count($prices)===16", "count($prices)===128")
            .replace("$i===15?", "$i===127?")
        )
        ids = ask("clerk", op="setup")
        need(len(ids) == 128)
        data = {
            "versions": ask("versions"),
            "ids": ids,
            "edits": [],
            "normal": [],
            "hidden": [],
        }
        for size in [128, 32, 16]:
            for i in range(128 // size):
                (home / f"approved-{size}-{i}.csv").write_bytes(
                    small.approval(ids[i * size : (i + 1) * size])
                )
        for hidden in (False, True):
            data["edits"].append(
                ask(
                    "clerk",
                    op="change",
                    prices=[96000] * 128,
                    fee=4000,
                    held=0,
                    bad="hide_last" if hidden else "",
                )
            )
            for size in [128, 32, 16]:
                data["hidden" if hidden else "normal"].append(
                    partition(home, call, size, hidden)
                )
            if not hidden:
                data["carts"] = [
                    ask("clerk", op="guest", sku=ids[i][0]) for i in (0, 64, 127)
                ]
                for method in ["loop", "serial"]:
                    row, _ = small.load(
                        call, home / "approved-128-0.csv", 128, 1, method
                    )
                    data[method] = row
                    print(
                        method,
                        round(row["ns"] / 1e6),
                        "ms",
                        file=sys.stderr,
                        flush=True,
                    )
        data["end"] = ask("clerk", op="close")
        return data


if __name__ == "__main__":
    need(
        Path.cwd() == small.ROOT
        and [n for _, n in socket.if_nameindex()] == ["lo"]
        and sys.argv[1:] == ["--run"]
    )
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), sort_keys=True, separators=(",", ":")))
