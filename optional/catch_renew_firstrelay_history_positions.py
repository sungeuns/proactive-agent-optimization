"""Separate byte-budget comparison with persistent positions. No watched IDs."""

import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstrelay_history_source as sim

ROOT, need, data = sim.ROOT, sim.need, sim.data
PLAN = ROOT / "research/catch-renew-firstrelay-history-positions-plan.ko.md"
LIMIT = 16384
MODES = ("full", "dense", "sparse", "smaller")


def pins():
    sha = sim.source.previous.sha
    return {"plan": sha(PLAN), "source": sha(Path(__file__)), "base": sim.pins()}


def transfer(packet):
    wire = gzip.compress(data.encode(packet), compresslevel=6, mtime=0)
    pieces = [wire[i : i + LIMIT] for i in range(0, len(wire), LIMIT)]
    parsed = json.loads(gzip.decompress(b"".join(pieces)))
    need(parsed == packet)
    return parsed, {"gzip": len(wire), "requests": len(pieces)}


def public(v):
    if v > 0:
        return v
    return {data.OFF: 0, 0: None, data.GAP: -1}[v]


def unpack(message, known, anchor, saved):
    tick, kind, base, added, payload = message
    need(type(tick) is int and tick > anchor)
    need(added == sorted(set(added)) and not set(known).intersection(added))
    indexed = known + added
    if kind == "blank":
        need(not added and not payload and base == 0)
        return indexed, [-1] * len(known)
    if kind == "full":
        need(len(payload) == len(indexed) and base == 0)
        return indexed, payload
    need(kind == "diff" and 0 < anchor == base and len(saved) == len(known))
    changes, new = payload
    need(len(changes) % 2 == 0 and len(new) == len(added))
    result = list(saved)
    prior = -1
    for i in range(0, len(changes), 2):
        skip, price = changes[i : i + 2]
        need(type(skip) is int and skip > 0)
        prior += skip
        need(prior < len(known) and result[prior] != price)
        result[prior] = price
    return indexed, result + new


def encode_changes(saved, vector):
    prev = -1
    changes = []
    for pos, old in enumerate(saved):
        if vector[pos] != old:
            changes.extend([pos - prev, vector[pos]])
            prev = pos
    return [changes, vector[len(saved) :]]


def analyze(tables):
    aliases = {}
    used = set()
    known = []
    positions = set()
    anchor = 0
    saved = []
    records = []
    history = []
    for tick, table in enumerate(tables, 1):
        current = sim.board(table, aliases, used)
        added = sorted(current.keys() - positions)
        sparse_full = [[k, public(current[k])] for k in sorted(current)]
        decoded, full = transfer([tick, "ids", 0, [], sparse_full])
        wanted = dict(decoded[-1])
        vector = [wanted.get(k, -1) for k in known + added]
        packet, dense = transfer(
            [tick, "full" if wanted else "blank", 0, added, vector if wanted else []]
        )
        keys, restored = unpack(packet, known, anchor, saved)
        need(restored == vector)
        edits = len(current)
        if anchor and current:
            change = encode_changes(saved, vector)
            edits = len(change[0]) // 2 + len(added)
            compact, sparse = transfer([tick, "diff", anchor, added, change])
            names, answer = unpack(compact, known, anchor, saved)
            need(names == keys and answer == vector)
        else:
            sparse = dense
            answer = restored
        use_full = dense["gzip"] <= sparse["gzip"]
        actual = restored if use_full else answer
        board = {k: v for k, v in zip(keys, actual, strict=True) if v != -1}
        need(board == wanted and len(keys) == len(used))
        # Verify every historical reason via equality of the decoded per-tick source.
        history.append(
            {
                k: (data.OFF if v == 0 else 0 if v is None else v)
                for k, v in board.items()
            }
        )
        need(history[-1] == current)
        records.append(
            {
                "full": full,
                "dense": dense,
                "sparse": sparse,
                "smaller": dense if use_full else sparse,
                "keys": len(keys),
                "edits": edits,
                "base": anchor,
            }
        )
        positions.update(added)
        known = keys
        if current:
            anchor = tick
            saved = actual
    return {"plates": records, "reasons": sim.evidence(history)}


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    for meta in files:
        parts, _ = data.panel(root, meta, wool, stores, audits)
        for s in stores:
            panels[s].append(parts[s])
    return {str(s): analyze(panels.pop(s)) for s in stores}


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))
