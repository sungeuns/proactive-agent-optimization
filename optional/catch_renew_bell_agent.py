"""A fixed, isolated OpenClaw command. Its only source is the lab's loopback shop."""

import http.client
import json
import os
import socket
import time
from pathlib import Path

from tools.offerwatch_renew_bell import MODES, choose, parse, require

DIR = Path("/tmp/home/bell")


def now():
    return time.time_ns() // 1000000


def run():
    require(
        os.getcwd().startswith("/tmp/")
        and [k for _, k in socket.if_nameindex()] == ["lo"]
    )
    f = DIR / "private"
    if not f.is_file():
        return
    local = f.read_bytes()
    index, port, since, consent, middle = json.loads(local)
    require(type(index) is int and 0 <= index < 24)
    require(type(port) is int and 1024 < port < 65536)
    out = DIR / str(index)
    if out.exists():
        return
    read = {}
    begin = now()

    def current():
        return consent is True and f.is_file() and local == f.read_bytes()

    for k in range(4):
        if not current():
            break
        lane = MODES[(index + k) % 4]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=7)
        try:
            t = now()
            conn.request("GET", "/" + lane)
            reply = conn.getresponse()
            require(
                reply.status == 200 and reply.getheader("Content-Type") == "text/html"
            )
            raw = reply.read(16385)
            rows = parse(raw.decode("ascii"), now())
            read[lane] = [t, now(), len(raw), rows]
        finally:
            conn.close()
    at = now()
    picks = {k: [] for k in (*MODES, "visit")}
    if len(read) == len(MODES) and current():
        picks.update({k: choose(r[-1], since, at, consent) for k, r in read.items()})
        picks["visit"] = choose(read["plain"][-1], since, at, consent, middle)
    if not current():
        picks = {k: [] for k in picks}
    raw = [begin, at, picks, {k: r[:3] for k, r in read.items()}]
    scratch = DIR / "pending"
    scratch.write_text(json.dumps(raw, separators=(",", ":")))
    scratch.replace(out)


if __name__ == "__main__":
    try:
        run()
    except (ValueError, OSError, http.client.HTTPException, RuntimeError, TypeError):
        raise SystemExit(2) from None
    print("NO_REPLY")
