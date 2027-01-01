"""Choose product reads locally. No event or file is evidence of a discount."""

import http.client
import json
import re
import sys

N = 64
MAX = 10**15
ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    RecursionError,
    OSError,
    http.client.HTTPException,
)


def need(value):
    if not value:
        raise ValueError("Invalid local snapshot")


def natural(i):
    return type(i) is int and 0 <= i < MAX


def decode(raw, kind):
    need(type(raw) is str and 0 < len(raw) <= 2048)
    row = json.loads(raw)
    need(
        type(row) is dict
        and list(row) == (["run", "end"] if kind == "head" else ["run", "end", "ids"])
    )
    need(json.dumps(row, separators=(",", ":")) == raw)
    run, end = row["run"], row["end"]
    need(type(run) is str and re.fullmatch("[a-f0-9]{16}", run) and natural(end))
    if kind != "head":
        ids = row["ids"]
        length = min(end, N) if kind == "tail" else ((end - 1) % N + 1)
        need(
            type(ids) is list
            and len(ids) == length
            and all(natural(i) and i for i in ids)
        )
    return row


def choose(active, cursor, read, mode="head", force=False):
    """Use only with one unchanged watch set on one enrolled store.
    Commit checkpoint only after all requested product reads succeed.
    """
    need(mode in ("head", "tail", "hybrid"))
    ids = sorted(set(active))
    need(all(natural(i) and i for i in active) and len(ids) == len(active))
    if not ids:
        return {"kind": "off", "check": [], "checkpoint": None}
    key = "head" if mode == "head" else "tail"
    try:
        current = decode(read(key + ".json"), key)
    except ERRORS:
        return {"kind": "offline", "check": ids, "checkpoint": None}
    run, end = current["run"], current["end"]
    checkpoint = {"run": run, "end": end}

    def full(reason):
        return {"kind": reason, "check": ids, "checkpoint": checkpoint}

    if not cursor:
        return full("start")
    if (
        type(cursor) is not dict
        or cursor.get("run") != run
        or not natural(cursor.get("end"))
        or cursor["end"] > end
    ):
        return full("reset")
    if force:
        return full("audit")
    start = cursor["end"]
    if start == end:
        return {"kind": "idle", "check": [], "checkpoint": checkpoint}
    first = start // N
    if first < (end - 1) // N - N + 1:
        return full("retention")
    known = {}
    if key == "tail":
        if mode == "tail" and end - start > N:
            return full("overflow")
        known.update(enumerate(current["ids"], end - len(current["ids"])))
    until = end if key == "head" else max(start, end - N)
    try:
        for index in range(first, (until + N - 1) // N if until > start else first):
            fragment = decode(read(f"{run}-{index}.json"), "part")
            high = fragment["end"]
            need(
                fragment["run"] == run
                and (high - 1) // N == index
                and high >= min((index + 1) * N, until)
            )
            for pos, pid in enumerate(fragment["ids"], index * N):
                if pos >= end:
                    break
                need(known.setdefault(pos, pid) == pid)
        changes = {known[pos] for pos in range(start, end)}
    except ERRORS:
        return full("repair")
    return {
        "kind": "changes",
        "check": sorted(changes.intersection(ids)),
        "checkpoint": checkpoint,
    }


def demo():
    run = "0123456789abcdef"
    old = {"run": run, "end": 0}

    def body(end, ids):
        return json.dumps({"run": run, "end": end, "ids": ids}, separators=(",", ":"))

    files = {
        "head.json": json.dumps({"run": run, "end": 65}, separators=(",", ":")),
        "tail.json": body(65, [74] * 64),
        run + "-0.json": body(64, [10] + [74] * 63),
        run + "-1.json": body(65, [74]),
    }
    return {
        mode: choose([10, 22], old, files.__getitem__, mode)
        for mode in ("head", "tail", "hybrid")
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--demo"]:
        print(json.dumps(demo()))
    elif len(sys.argv) == 1:
        try:
            raw = sys.stdin.buffer.read(2_000_001)
            need(len(raw) <= 2_000_000)
            req = json.loads(raw)
            data = req.pop("files")
            need(type(data) is dict)
            print(json.dumps(choose(read=data.__getitem__, **req)))
        except ERRORS + (AttributeError,):
            raise SystemExit("Invalid request")
    else:
        raise SystemExit("Use --demo or provide JSON on stdin")
