"""Exercise real approval deadlines on isolated stdio pipes with two released ZIPs."""

import argparse
import ctypes
import hashlib
import json
import os
import select
import socket
import struct
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEM = "lantern-latch-pulse-confirm-clock"
PINS = {
    "Assistant": "42e91e0152aa1afa4170a6e3775feec26a088a0c44e9de0e399e095a27b6e1ad",
    "Changes": "b1c3f954b4af8c8a87e3d09b252be754c88bbb20872e997b27447e22f2ef715c",
}
CASES = ("legacy_idle", "legacy_partial", "modern_idle", "modern_partial")
SERIES, SKU, CAP = "QuartzShop", "QUARTZ", 97321171
SOURCE, DEVICE = "merchant.db", "personal.db"
CAPS = {"elicitation": {"form": {}}}
CLIENT = {"name": "clock-probe", "version": "1"}
METHOD = "check_saved_price_alerts"
PY = ["/usr/bin/python3", "-I", "-B"]
PIPE = subprocess.PIPE


def require(condition):
    if not condition:
        raise ValueError("Approval clock check failed")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, allow_nan=False) + "\n").encode()


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


@contextmanager
def opens(folder):
    """Observe unique DB files opened in this interval, including read-only opens."""
    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    require(fd >= 0)
    seen = set()
    try:
        targets = {
            libc.inotify_add_watch(fd, os.fsencode(folder / name), 0x20)
            for name in (SOURCE, DEVICE)
        }
        require(len(targets) == 2 and min(targets) >= 0)
        yield seen
        while select.select([fd], [], [], 0)[0]:
            for wd, mask, _, size in struct.iter_unpack("iIII", os.read(fd, 65536)):
                require(wd in targets and mask == 0x20 and size == 0)
                seen.add(wd)
    finally:
        os.close(fd)


def watch(folder, command, *args, data=b""):
    run = subprocess.run(
        [*PY, "/lab/Changes.zip", "watch", command, *args],
        cwd=folder,
        input=data,
        capture_output=True,
        check=False,
        timeout=8,
    )
    require(run.returncode == 0 and not run.stderr)
    return json.loads(run.stdout)


def capture(folder, offset, total):
    now = int(time.time())

    def stamp(seconds):
        return datetime.fromtimestamp(now + seconds, UTC).isoformat()

    data = (
        "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
        f"{SKU},120000000 KRW,{total - 4000} KRW,{stamp(-60)}/{stamp(600)},"
        f"KR:::4000 KRW,in_stock,{stamp(offset)}\n"
    )
    return watch(folder, "capture", SOURCE, SERIES, data=data.encode())["through"]


def receive(proc, timeout=4):
    require(select.select([proc.stdout], [], [], timeout)[0])
    raw = proc.stdout.readline(65537)
    require(len(raw) <= 65536 and raw.endswith(b"\n"))
    msg = json.loads(raw)
    require(msg["jsonrpc"] == "2.0")
    body = json.dumps(msg)
    for marker in (
        SERIES,
        SKU,
        str(CAP),
        str(CAP + 1),
        SOURCE,
        DEVICE,
        "/tmp/",
        CLIENT["name"],
    ):
        require(marker not in body)
    return msg


def stream(folder, case, stack):
    modern = case.startswith("modern")
    meta = (
        {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": CLIENT,
                "io.modelcontextprotocol/clientCapabilities": CAPS,
            }
        }
        if modern
        else {}
    )

    def request(key, method, **params):
        return encode(
            {"jsonrpc": "2.0", "id": key, "method": method, "params": meta | params}
        )

    def result(key, timeout=4):
        msg = receive(proc, timeout)
        require(set(msg) == {"jsonrpc", "id", "result"} and msg["id"] == key)
        return msg["result"]

    def ask(key):
        proc.stdin.write(request(key, "tools/call", name=METHOD, arguments={}))
        if modern:
            reply = result(key)
            require(set(reply) == {"resultType", "inputRequests", "requestState"})
            require(reply["resultType"] == "input_required")
            form, token = reply["inputRequests"]["confirm"], reply["requestState"]
        else:
            form = receive(proc)
            token = form["id"]
        require(form["method"] == "elicitation/create" and type(token) is str and token)
        require(form["params"]["requestedSchema"]["required"] == ["review"])
        yes = {"action": "accept", "content": {"review": True}}
        if modern:
            return request(
                key + 1,
                "tools/call",
                name=METHOD,
                arguments={},
                requestState=token,
                inputResponses={"confirm": yes},
            ), token
        return encode({"jsonrpc": "2.0", "id": token, "result": yes}), token

    def snapshot():
        return {f.name: f.read_bytes() for f in folder.iterdir()}

    with opens(folder) as initial:
        proc = stack.enter_context(server(folder))
        if modern:
            proc.stdin.write(request(1, "server/discover"))
            require(result(1)["supportedVersions"] == ["2026-07-28"])
        else:
            proc.stdin.write(
                request(
                    1,
                    "initialize",
                    clientInfo=CLIENT,
                    capabilities=CAPS,
                    protocolVersion="2025-11-25",
                )
            )
            require(result(1)["protocolVersion"] == "2025-11-25")
            proc.stdin.write(
                encode({"jsonrpc": "2.0", "method": "notifications/initialized"})
            )
        late, token = ask(2)
        start = time.monotonic()
        if case.endswith("partial"):
            proc.stdin.write(late[:-2])
            late = late[-2:]
    require(not initial)
    before = time.monotonic()
    require(capture(folder, -1, CAP) == 2)
    update = watch(folder, "resume", DEVICE, SOURCE, SERIES)
    finished = time.monotonic()
    require(finished - start < 30 and update["status"] == "updated")
    require(update["pending"] == {SKU: {"origin": 2, "through": 2, "total": CAP}})
    expected = snapshot()
    stats = {"update_ms": round(1000 * (finished - before))}
    denial = {
        "isError": True,
        "content": [{"type": "text", "text": "Check not authorized or unavailable"}],
    }
    with opens(folder) as waiting:
        if not modern:
            notice = receive(proc, 33)
            require(notice["method"] == "notifications/cancelled")
            require(notice["params"] == {"requestId": token})
            require(result(2) == denial)
            stats["timeout_ms"] = round(1000 * (time.monotonic() - start))
        require(
            not select.select(
                [proc.stdout], [], [], max(0, start + 31 - time.monotonic())
            )[0]
        )
        stats["late_ms"] = round(1000 * (time.monotonic() - start))
        proc.stdin.write(late)
        if modern:
            require(result(3) == denial | {"resultType": "complete"})
        # A following response proves that even the ignored legacy frame was processed.
        proc.stdin.write(request(4, "tools/list"))
        require(result(4)["tools"][0]["name"] == METHOD)
        fresh, new_token = ask(5)
        require(new_token != token)
    require(not waiting and snapshot() == expected)
    with opens(folder) as approved:
        proc.stdin.write(fresh)
        reply = result(6 if modern else 5)
    status = {"status": "needs_verification", "may_display": False, "sample": False}
    require(
        reply["isError"] is False
        and encode(reply["structuredContent"]) == encode(status)
    )
    [text] = reply["content"]
    require(
        text["type"] == "text" and encode(json.loads(text["text"])) == encode(status)
    )
    require(len(approved) == 2 and snapshot() == expected)
    proc.stdin.close()
    require(
        proc.wait(timeout=3) == 0 and not proc.stderr.read() and not proc.stdout.read()
    )
    require(
        watch(folder, "resume", DEVICE, SOURCE, SERIES)["pending"] == update["pending"]
    )
    stats.update(
        preapproval_files=len(initial | waiting),
        approved_files=len(approved),
        late_denied=1,
        pending_preserved=1,
        fresh_success=1,
    )
    return start, stats


def trial(case):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        (folder / "limits.json").write_bytes(encode({SKU: CAP}))
        require(capture(folder, -10, CAP + 1) == 1)
        require(
            watch(folder, "start", DEVICE, SOURCE, SERIES, "limits.json")["status"]
            == "enrolled"
        )
        with ExitStack() as stack:
            return stream(folder, case, stack)


@contextmanager
def server(folder):
    with subprocess.Popen(
        [
            *PY,
            "/lab/Assistant.zip",
            "serve",
            "--source",
            SOURCE,
            "--device",
            DEVICE,
            "--series",
            SERIES,
            "--lang",
            "ko",
        ],
        cwd=folder,
        stdin=PIPE,
        stdout=PIPE,
        stderr=PIPE,
        bufsize=0,
    ) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()


def worker():
    require(Path(__file__) == Path("/lab/clock.py"))
    require([name for _, name in socket.if_nameindex()] == ["lo"])
    require(not Path("/home").exists() and not Path("/root").exists())
    require(
        all(digest(Path("/lab") / (name + ".zip")) == pin for name, pin in PINS.items())
    )
    os.umask(0o077)
    with ThreadPoolExecutor(4) as pool:
        starts, rows = zip(*pool.map(trial, CASES), strict=True)
    return {
        "overlap_ms": round(1000 * (30 - max(starts) + min(starts))),
        "cases": dict(zip(CASES, rows, strict=True)),
    }


def metadata():
    return {"sha256": PINS, "plan": digest(ROOT / "research" / (STEM + "-plan.ko.md"))}


def validate(doc):
    require(set(doc) == {"sha256", "plan", "overlap_ms", "cases"})
    require(all(doc[k] == v for k, v in metadata().items()))
    require(type(doc["overlap_ms"]) is int and 0 < doc["overlap_ms"] <= 30000)
    require(set(doc["cases"]) == set(CASES))
    counts = {
        "late_denied": 1,
        "pending_preserved": 1,
        "fresh_success": 1,
        "preapproval_files": 0,
        "approved_files": 2,
    }
    for case, row in doc["cases"].items():
        fields = set(counts) | {"late_ms", "update_ms"}
        if case.startswith("legacy"):
            fields.add("timeout_ms")
            require(29900 <= row["timeout_ms"] <= 33000)
        require(set(row) == fields and all(type(v) is int for v in row.values()))
        require(counts.items() <= row.items() and row["late_ms"] >= 31000)
        require(0 < row["update_ms"] < 30000)


def measure():
    cmd = [
        "/usr/bin/bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--chdir",
        "/tmp",
        "--clearenv",
        "--setenv",
        "HOME",
        "/tmp/home",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--ro-bind",
        Path(__file__).resolve(),
        "/lab/clock.py",
    ]
    for name in PINS:
        path = ROOT / "artifacts" / f"OfferWatch-{name}.zip"
        if not path.exists():
            path = ROOT / path.name
        cmd.extend(["--ro-bind", path, f"/lab/{name}.zip"])
    run = subprocess.run(
        [*cmd, "--", *PY, "/lab/clock.py", "--worker"],
        stdin=subprocess.DEVNULL,
        stdout=PIPE,
        timeout=60,
        check=True,
    )
    return metadata() | json.loads(run.stdout)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.worker:
        print(json.dumps(worker()))
    else:
        output = ROOT / "results/measured" / (STEM + ".json")
        data = measure() if args.measure else json.loads(output.read_bytes())
        validate(data)
        print(json.dumps(data, sort_keys=True, indent=2))
