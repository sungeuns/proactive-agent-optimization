"""Share one public history across reconnecting devices with different start revisions."""

import zlib
from collections import Counter
from itertools import groupby, pairwise

from tools import lantern_latch_recover as recovery

from . import lantern_latch_replay as replay
from .lantern_latch_wire import ROOT, f, need, resume, seller

FILE = ROOT / "results/lantern-latch-windows.json"


def packed(obj):
    raw = obj if type(obj) is bytes else f.encode(obj)
    # Smaller of raw body and a DEFLATE stream inside the gzip wrapper.
    stream = zlib.compressobj(6, zlib.DEFLATED, 31)
    return len(raw), min(len(raw), len(stream.compress(raw) + stream.flush()))


def table(doc, matrices, key):
    rows = []
    for start, end, path in matrices:
        values = key(path)
        if rows and rows[-1][2] == values:
            rows[-1][1] = end
        else:
            rows.append([start, end, values])
    return {name: value for name, value in doc.items() if name != "peaks"} | {
        "prices": rows
    }


def measure():
    data = replay.trial.load("repeat")
    replay.trial.summarize(data["record"], True)
    rows = data["record"]["rows"]
    boards = []
    carts = []
    doc = None
    sizes = Counter()
    groups = {str(n): Counter() for n in (1, 2, 4, 8, 16, 24)}
    total = Counter()
    profiles = replay.roster()
    for end, row in enumerate(rows, 1):
        packet = row["full"][1][0]
        need(packet["seq"] == end)
        board = seller.advisory(packet["state"], end)
        boards.append(board)
        doc = resume.advance(doc, board)
        need(resume.read(f.encode(doc)) == resume.read(resume.page(doc)) == doc)
        carts.append(
            {
                code: int(r[1]["cart"]["totals"]["total_price"])
                for code, r in zip(replay.SAMPLES, row["truth"], strict=True)
            }
        )
        if end == 1:
            continue
        cuts = sorted({int(r[0]) for b in boards for r in b["totals"]} | {100000})
        matrices = []
        for low, stop in pairwise(cuts):
            code = f"{low:05d}"
            path = [
                next(p for a, b, p in board["totals"] if a <= code <= b)
                for board in boards
            ]
            matrices.append((code, f"{stop - 1:05d}", path))
            for origin in range(1, end + 1):
                expected = (max(path[origin - 1 :]), path[-1])
                need(resume.quote(doc, code, origin) == expected)
                need(resume.quote(doc, f"{stop - 1:05d}", origin) == expected)
                total["range_origins"] += 1
        packets = {
            "current": board,
            "full": table(doc, matrices, lambda path: path),
            "peaks": doc,
            "html": resume.page(doc),
            "changes": table(
                doc,
                matrices,
                lambda path: [
                    [n, v] for n, v in enumerate(path, 1) if n == 1 or v != path[n - 2]
                ],
            ),
        }
        for label, body in packets.items():
            raw, z = packed(body)
            sizes[label] += raw
            sizes[label + "_gzip"] += z
        for begin in range(1, end):
            specific = table(
                doc, matrices, lambda path, at=begin: [max(path[at - 1 :]), path[-1]]
            )
            specific["first"] = begin
            raw, z = packed(specific)
            sizes["one_start_all"] += raw
            sizes["one_start_all_gzip"] += z
            if begin == end - 1:
                sizes["one_start"] += raw
                sizes["one_start_gzip"] += z
            a = {k: boards[begin - 1][k] for k in f.HEAD.split()}
            b = {k: board[k] for k in f.HEAD.split()}
            for member in profiles:
                code, cap = member["code"], member["cap"]
                path = [prices[code] for prices in carts[begin - 1 :]]
                changes = [p for p, _ in groupby(path)]
                last = None
                for seq, (before, after) in enumerate(pairwise(path), begin + 1):
                    if after > cap:
                        last = None
                    elif before > cap:
                        last = seq
                found = recovery.candidate(doc, a, code, cap, b)
                need(found == last)
                known = path[0] > cap >= path[-1]
                counts = {
                    "comparisons": 1,
                    "new": int(last is not None),
                    "snapshot": int(known),
                }
                for n in (2, 4, 8):
                    hit = known or path[-1] <= cap < max(changes[-n:])
                    need(not hit or last is not None)
                    counts["last_" + str(n)] = int(hit)
                counts["peaks"] = int(found is not None)
                total.update(counts)
                if str(end - begin) in groups:
                    groups[str(end - begin)].update(counts)
    return {
        "source": replay.trial.PINS["repeat"],
        "states": len(rows),
        "clock_enforced": False,
        "controls": len(carts) * len(replay.SAMPLES),
        "total": dict(total),
        "gaps": groups,
        "bytes": dict(sizes),
    }


if __name__ == "__main__":
    result = measure()
    need(FILE.read_bytes() == replay.canonical(result))
    print(result)
