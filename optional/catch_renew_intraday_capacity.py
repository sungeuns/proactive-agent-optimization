"""Explore the two fixed encodings at the local 4096-byte notice boundary."""

import gzip
import hashlib
import json
import sys
from pathlib import Path

from tools import offerwatch_renew_intraday_agent as agent
from tools import offerwatch_renew_intraday_feed as feed

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-intraday-capacity.json"
DAY = "2026-12-30"
BASE = 1798588800000
STEP = 1500
HOLD = 1200
WIDTH = 4096
N = 200
SCENES = ("fall", "rise", "alternate", "noon")
FORMATS = ("html", "json")
need = agent.need


def offer(scene, n):
    need(scene in SCENES and 1 <= n <= 10000)
    start = BASE + (43200000 if scene == "noon" else 0)
    lines = [feed.HEADER]
    for j in range(n):
        offset = j if scene == "rise" else j % 2 if scene == "alternate" else -j
        a = start + j * STEP
        lines.append(
            f"Demo,RP-01,63122,{j + 1},{a},{a + STEP},{120000 + offset},4000,1"
        )
    t = start + n * STEP
    lines.append(f"Demo,RP-01,63122,{n + 1},{t},{t + 20000},96000,4000,1")
    return ("\n".join(lines) + "\n").encode()


def expected(row, rows, fmt):
    """Count rejected bytes too. Never bypass the size limit to publish."""
    current = agent.daybook.encode(row, fmt)
    if fmt == "html":
        out = "<p>당일 유지 기준 1200ms</p>"
        out += "".join(
            f"<p>구간 {a}~{b}ms 배송포함 {p}원 재고 {stock}</p>"
            for a, b, p, stock in rows
        )
        return current + out.encode()
    return json.dumps(
        {"current": json.loads(current), "minimum_ms": HOLD, "intervals": rows},
        separators=(",", ":"),
    ).encode()


def probe(raw, row, periods, fmt, full):
    rows = periods if full else agent.spans.select(periods, HOLD)
    reference = expected(row, rows, fmt)
    size = len(reference)
    try:
        body = feed.compile_offer(raw, DAY, HOLD, fmt, full)
    except ValueError:
        need(size > WIDTH)
        return [size, len(rows), False]
    need(
        size <= WIDTH and reference == body and agent.decode(body) == (row, rows, HOLD)
    )
    return [size, len(rows), True]


def sweep(scene):
    records = {
        fmt + "-" + method: [] for fmt in FORMATS for method in ("full", "compact")
    }
    for n in range(1, N + 1):
        raw = offer(scene, n)
        row, periods = feed.parse(raw)
        for fmt in FORMATS:
            for method in ("full", "compact"):
                records[fmt + "-" + method].append(
                    probe(raw, row, periods, fmt, method == "full")
                )
    out = {}
    for k, table in records.items():
        count = sum(r[2] for r in table)
        need(count > 0 and all(r[2] == (j < count) for j, r in enumerate(table)))
        out[k] = {
            "passed": count,
            "lastPassBytes": table[count - 1][0],
            "firstReject": count + 1 if count < N else None,
            "firstRejectBytes": table[count][0] if count < N else None,
            "at100": table[99],
            "at200": table[-1],
        }
    return out


def decision(row, device, body):
    record = agent.a.history(row[:3], [130000] * 7, BASE // agent.a.DAY, compact=False)
    status, item = agent.decide(device, body, record, row[4] + 1)
    need(
        status in ("candidate", "unproven")
        and (item is not None) == (status == "candidate")
    )
    return bool(item)


def truncation(fmt):
    row, periods = feed.parse(offer("fall", N))
    need(agent.spans.select(periods, HOLD) == periods)
    records = {}
    for side in ("first", "last"):

        def pick(k, side=side):
            return periods[:k] if side == "first" else periods[-k:]

        count = max(
            k for k in range(1, N + 1) if len(expected(row, pick(k), fmt)) <= WIDTH
        )
        body = agent.publish(row, pick(count), HOLD, fmt)
        missed = []
        for i, (start, _, price, _) in enumerate(periods):
            # Only i has sufficient time *and* a price over this watch's limit.
            device = {
                "kind": "intraday-1",
                "scope": row[:3],
                "active": True,
                "include": True,
                "created": BASE + start,
                "claimed": -1,
                "sustained": HOLD,
                "minimum": 5000,
                "cap": price - 1,
            }
            need(agent.spans.matches(periods, start, HOLD, price - 1))
            need(decision(row, device, agent.publish(row, [periods[i]], HOLD, fmt)))
            ok = decision(row, device, body)
            need(ok == (periods[i] in pick(count)))
            if not ok:
                missed.append(i + 1)
        records[side] = {
            "retained": count,
            "bytes": len(body),
            "missed": len(missed),
            "firstMiss": missed[0],
            "lastMiss": missed[-1],
        }
    return records


def compressed(n):
    row, rows = feed.parse(offer("fall", n))
    sizes = {}
    for fmt in FORMATS:
        raw = expected(row, rows, fmt)
        wire = gzip.compress(raw, compresslevel=9, mtime=0)
        need(gzip.decompress(wire) == raw)
        try:
            agent.decode(gzip.decompress(wire))
        except ValueError:
            need(len(raw) > WIDTH)
        else:
            need(len(raw) <= WIDTH)
        sizes[fmt] = {
            "bytes": len(raw),
            "gzip": len(wire),
            "accepted": len(raw) <= WIDTH,
        }
    return sizes


def payload():
    names = [
        "tools/offerwatch_renew_" + k + ".py"
        for k in (
            "intraday",
            "intraday_agent",
            "intraday_feed",
            "daybook",
            "daybook_agent",
            "arrival",
            "reprice_duration",
        )
    ]
    names.append("optional/catch_renew_intraday_capacity.py")
    return {
        "sources": {
            k: hashlib.sha256((ROOT / k).read_bytes()).hexdigest() for k in names
        },
        "maxBytes": WIDTH,
        "stepMs": STEP,
        "minimumMs": HOLD,
        "maxTested": N,
        "sweeps": {scene: sweep(scene) for scene in SCENES},
        "gzip": {str(n): compressed(n) for n in (67, 100, 163, 200)},
        "truncated": {fmt: truncation(fmt) for fmt in FORMATS},
    }


def main():
    need(sys.argv[1:] in ([], ["--write"]))
    data = payload()
    serialized = (json.dumps(data, indent=2) + "\n").encode()
    if sys.argv[1:] == ["--write"]:
        OUT.write_bytes(serialized)
    need(OUT.read_bytes() == serialized)
    print(
        "intraday capacity", {k: v["passed"] for k, v in data["sweeps"]["fall"].items()}
    )


if __name__ == "__main__":
    main()
