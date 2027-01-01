"""One loopback-only seller command, actual WP-CLI scans and missed term edits."""

import argparse
import hashlib
import json
import shutil
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from queue import Queue

from tools.sale_times import require, unique

from . import switch_store as shop
from . import switch_update
from .fold import clock, digest

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/switch-cli-plan.ko.md"
OUT = ROOT / "results/measured/switch-cli.json"
PIN = "ed0833abad32c43845f66ed1224a8ab749f1440b5aba95248d0b1e6103e06838"
WATCH = ROOT / "tools/switch_watch.cjs"
FORMATS = ("json", "html", "price")
CODES = ("63122", "04524")

# Only the Node child receives this temporary wrapper in its PATH. It delegates
# every command to the original isolated wp and forwards the exact JSON bytes.
TRACE = """import hashlib, os, subprocess, sys, time
from pathlib import Path
root = Path(os.environ["OW_LAB"])
start = time.time_ns() // 1000000
begin = time.monotonic_ns()
raw = subprocess.check_output([root / "wp", *sys.argv[1:]])
elapsed = (time.monotonic_ns() - begin) // 1000000
finish = time.time_ns() // 1000000
with (root / "trace/scans").open("a") as f:
    print(start, finish, hashlib.sha256(raw).hexdigest(), elapsed, file=f)
sys.stdout.buffer.write(raw)
"""


def reference(ask, export):
    before = clock()
    snapshot = export()
    after = clock()
    prices = shop.public(ask)
    carts = {pc: shop.quote(ask, ["X37", "X38"], pc) for pc in CODES}
    return {
        "start": before,
        "finish": after,
        "snapshot": snapshot,
        "prices": prices,
        "carts": carts,
        "done": clock(),
    }


def stream(port, fmt, queue=None):
    client = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        client.request("GET", "/" + fmt, headers={"Accept": "text/event-stream"})
        response = client.getresponse()
        require(
            response.status == 200
            and response.getheader("Content-Type") == "text/event-stream; charset=utf-8"
            and response.getheader("Cache-Control") == "no-store, no-transform"
        )
        require(
            [response.readline() for _ in range(3)]
            == [b"retry: 1000\n", b": open\n", b"\n"]
        )
        opened = clock()
        frames = []
        while True:
            line = response.readline(16392)
            if line == b"event: stop\n":
                require(
                    response.readline() == b"data: stopped\n"
                    and response.readline() == b"\n"
                    and response.read() == b""
                )
                return {"opened": opened, "frames": frames, "stopped": clock()}
            require(
                line.startswith(b"data: ")
                and line.endswith(b"\n")
                and response.readline() == b"\n"
            )
            body = line[6:-1].decode("utf-8")
            frames.append([clock(), body])
            if queue is not None:
                queue.put(json.loads(body)[2])
    finally:
        client.close()


def watch(ask, export, ids, runtime):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    trace = runtime["root"] / "trace"
    trace.mkdir(mode=0o700)
    with (trace / "wp").open("x") as f:
        f.write(f"#!{sys.executable} -B\n" + TRACE)
    (trace / "wp").chmod(0o700)
    env = runtime["env"] | {"PATH": str(trace) + ":" + runtime["env"]["PATH"]}
    initial = reference(ask, export)
    with socket.socket() as local:
        local.bind(("127.0.0.1", 0))
        port = local.getsockname()[1]
    start = clock()
    end = start + 10000
    args = [
        node,
        WATCH,
        runtime["site"],
        ",".join(map(str, ids)),
        "shop",
        "winter",
        str(end),
        "250",
        str(port),
        "--approve-local",
    ]
    queue = Queue()
    with (
        ThreadPoolExecutor(4) as pool,
        subprocess.Popen(
            args,
            cwd=runtime["root"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        ) as proc,
    ):
        try:
            require(proc.stdout.readline().startswith(f"공개 실습 포트 {port} ·"))
            jobs = {
                key: pool.submit(stream, port, key, queue if key == "json" else None)
                for key in FORMATS
            }
            require(queue.get(timeout=5) == 1)
            edit_start = clock()
            edit = switch_update.taxonomy_change(ask, "terms")
            edit_end = clock()
            require(queue.get(timeout=6) == 2)
            jobs["again"] = pool.submit(stream, port, "json")
            corrected = reference(ask, export)
            lines, stderr = proc.communicate(timeout=20)
            require(proc.returncode == 0 and not stderr)
            require(lines.splitlines() == ["새 공지 1", "새 공지 2"])
            streams = {key: job.result(timeout=5) for key, job in jobs.items()}
            require(queue.empty())
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=35)
    scans = []
    elapsed = []
    for line in (trace / "scans").read_text().splitlines():
        a, b, sha, ms = line.split()
        scans.append([int(a), int(b), sha])
        elapsed.append(int(ms))
    return {
        "plan": digest(PLAN),
        "versions": ask("versions"),
        "node": subprocess.check_output(
            [node, "--version"], env=env, text=True
        ).strip(),
        "start": start,
        "end": end,
        "pause": 250,
        "initial": initial,
        "corrected": corrected,
        "edit": {"start": edit_start, "finish": edit_end, **edit},
        "scans": scans,
        "elapsedMs": elapsed,
        "streams": streams,
        "revisions": [int(s.split()[-1]) for s in lines.splitlines()],
        "orders": ask("orders")["count"],
    }


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def public_docs(snapshot, revision, at, end):
    rows = [[s, p, int(assigned)] for s, p, _, assigned in snapshot["items"]]
    rates = [[k, *snapshot["zones"][k]] for k in ("63122", "default")]
    header = ["switch-1", ["shop", "KR", "KRW", "winter"], revision, at, end]
    first = f"switch-1 shop KR KRW winter revision {revision} from {at} until {end}"
    full = [
        first,
        "SKU Price Class",
        *[" ".join(map(str, r)) for r in rows],
        "Postcode Standard Class1 FreeFrom",
        *[" ".join(map(str, r)) for r in rates],
    ]
    price = [first, "SKU Price", *[f"{s} {p}" for s, p, _ in rows]]
    return {
        "json": compact([*header, rows, rates]),
        "html": "<pre>" + "<br>".join(full) + "</pre>",
        "price": "<pre>" + "<br>".join(price) + "</pre>",
    }


def check(data):
    require(data["plan"] == digest(PLAN) and data["orders"] == 0)
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    start, end = data["start"], data["end"]
    require(
        end - start == 10000 and data["pause"] == 250 and data["revisions"] == [1, 2]
    )
    before, after = data["initial"], data["corrected"]
    require(
        before["prices"]
        == after["prices"]
        == [[f"X{i:02d}", str(9700 + i)] for i in range(100)]
    )
    hashes = []
    for info, member in ((before, 37), (after, 38)):
        require(info["start"] < info["finish"] < info["done"])
        snap = info["snapshot"]
        require(
            snap
            == {
                "items": [
                    [s, p, "11000", i == member]
                    for i, (s, p) in enumerate(info["prices"])
                ],
                "zones": {"63122": [301, 0, 20000], "default": [301, 301, 20000]},
            }
        )
        hashes.append(hashlib.sha256((compact(snap) + "\n").encode()).hexdigest())
        for pc in CODES:
            for i, cart in zip((37, 38), info["carts"][pc], strict=True):
                fee = 0 if pc == "63122" and i == member else 301
                require(cart == [f"X{i}", str(9700 + i), str(9700 + i + fee), str(fee)])
    scans = data["scans"]
    require(
        len(scans) >= 3
        and [s[2] for s in scans] == [hashes[0]] + [hashes[1]] * (len(scans) - 1)
    )
    prev = start
    require(len(scans) == len(data["elapsedMs"]))
    for i, (a, b, _) in enumerate(scans):
        # The last in-flight scan can outlive the feed.
        require(prev <= a < b and a < end)
        require(abs(b - a - data["elapsedMs"][i]) <= 2)
        prev = b + data["pause"] - 1
    require(scans[2][1] < end)
    edit = data["edit"]
    require(edit["events"] == [] and edit["data"] is None and edit["readMs"] == 0)
    streams = data["streams"]
    require(set(streams) == {*FORMATS, "again"})
    frames = streams["json"]["frames"]
    require(
        before["done"]
        <= start
        < frames[0][0]
        <= edit["start"]
        <= edit["savedAt"]
        <= edit["finish"]
        < scans[1][0]
    )
    require(frames[1][0] <= after["start"] < after["done"] < end)
    for key, stream_data in streams.items():
        require(
            start <= stream_data["opened"] <= stream_data["frames"][0][0]
            and stream_data["stopped"] >= end
        )
        require(len(stream_data["frames"]) == (1 if key == "again" else 2))
    for i, info in enumerate((before, after)):
        at = json.loads(frames[i][1])[3]
        require((start if i == 0 else edit["savedAt"]) <= at <= scans[i][0])
        docs = public_docs(info["snapshot"], i + 1, at, end)
        for key in FORMATS:
            arrival, body = streams[key]["frames"][i]
            require(scans[i][1] <= arrival < end and body == docs[key])
    require(
        streams["again"]["opened"] >= frames[1][0]
        and streams["again"]["frames"][0][1] == frames[1][1]
        and streams["again"]["frames"][0][0] < end
    )
    return {
        "scans": len(scans),
        "completedBeforeEnd": sum(b < end for _, b, _ in scans),
        "savedToJsonMs": frames[1][0] - edit["savedAt"],
        "revisions": data["revisions"],
        "orders": data["orders"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        with switch_update.store() as state:
            data = watch(*state)
        print(
            "Child WP offsets",
            [(a - data["start"], b - data["start"]) for a, b, _ in data["scans"]],
            flush=True,
        )
        print(
            "SSE stop offsets",
            [s["stopped"] - data["end"] for s in data["streams"].values()],
            flush=True,
        )
        print(check(data))
        with OUT.open("x") as f:
            f.write(compact(data) + "\n")
    require(args.capture or digest(OUT) == PIN)
    print(digest(OUT), check(json.loads(OUT.read_bytes(), object_pairs_hook=unique)))


if __name__ == "__main__":
    main()
