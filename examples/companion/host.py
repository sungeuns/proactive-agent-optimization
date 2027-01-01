#!/usr/bin/python3 -I
"""Chromium native host. The private test launcher copies this beside owner.py."""

import json
import runpy
import struct
import sys
from pathlib import Path


def decode(stream):
    size = struct.unpack("=I", stream.read(4))[0]
    if not 1 <= size <= 64:
        raise ValueError("message length")
    data = stream.read(size)
    if size == len(data):
        for action in ("arm", "stop", "status"):
            if data == b'{"action":"' + action.encode() + b'"}':
                return action
    raise ValueError("unsupported command")


def respond(sender, folder, source):
    if sender != (folder / "origin.txt").read_text():
        raise ValueError("wrong caller")
    action = decode(source)
    owner = runpy.run_path(str(folder / "owner.py"))["Owner"]
    return owner(folder / "watch.db").handle(action)


if __name__ == "__main__":
    try:
        reply = respond(sys.argv[1], Path(__file__).resolve().parent, sys.stdin.buffer)
    except Exception:  # noqa: BLE001 - fail closed without disclosing host details
        reply = {"ok": False, "status": "unknown"}
    raw = json.dumps(reply).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(raw)) + raw)
