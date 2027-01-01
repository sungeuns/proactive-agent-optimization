"""Verify the dated-price intervention and enumerate timing and schedule errors."""

import errno
import json
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

from . import catch_renew_connect_live as live

ROOT, need, agent = live.ROOT, live.need, live.agent
TRACE = ROOT / "results/measured/catch-renew-connect.json"
OUT = ROOT / "results/catch-renew-connect.json"
PIN = "a4c90ca2d4769dd78de41e025cdf358e3ebe842727f1a63d29606fc94b23c04b"


FINAL = TRACE.with_name("catch-renew-connect-final.json")
REPEAT = "42908f8ad7ce23f64d085baa2e9fa7a51cdcc0c98846f22bbad7ab815b0d4b2c"


def aggregate(doc, *, historical=False):
    current = live.sources()
    if historical:
        # Historical trace and source digests are pinned together by PIN in study().
        changed = {k for k, v in current.items() if doc["sources"].get(k) != v}
        need(
            changed
            == {
                "tools/offerwatch_renew_connect_" + s + ".py"
                for s in ("agent", "claim", "cli", "pair")
            }
        )
    else:
        need(doc["sources"] == current)
    need(doc["engine"]["contexts"] == 14 and list(doc["readers"]) == live.LABELS)
    base = doc["base"]
    by = {}
    for fmt, reader in doc["readers"].items():
        first = live.export(fmt, base, base - 1)
        need(reader["initial"] == len(first))
        rows = agent.source.feed(live.read(fmt, first))
        schedule = live.times(fmt, base, rows)
        need(len(schedule) == (100 if fmt == "fast" else 10))
        verified = []
        bytes_read = len(first)
        grants = Counter()
        for t, c in zip(schedule, reader["calls"], strict=True):
            need(
                t == c["t"]
                and t * 1000 <= c["at"] <= c["seen"] <= c["done"] < (t + 1) * 1000
            )
            block = (t - base) // 10
            on = t == base + block * 10 + live.OFFSETS[block]
            p = f"P{block}"
            need(
                c["cart"]
                == {
                    p + str(i): [(100000 if on else 125000) + int(i == 1), i != 2]
                    for i in range(4)
                }
            )
            packet = live.export(fmt, base, t)
            need(c["bytes"] == len(packet))
            bytes_read += len(packet)
            current = agent.source.feed(live.read(fmt, packet))
            active = agent.status(
                current, (base + 110, live.watch(base, set())["items"]), t
            )["review"]
            if not on:
                need(not active and "frame" not in c and c["decisions"] == [])
                continue
            need(len(active) == 4 and all(end == t + 1 for _, _, end in active))
            need(
                c["decisions"]
                == [
                    [p + "0", "show", "skip"],
                    *[[p + str(i), "hold"] for i in range(1, 4)],
                ]
            )
            grants.update(v for decision in c["decisions"] for v in decision[1:])
            frame = c["frame"]
            need(
                frame["text"]
                == "상품 " + p + "0\n배송 포함 100,000원\n결제 전에 다시 확인하세요"
            )
            need(
                frame["nodes"] == 1
                and frame["count"] >= 2
                and 0 < frame["largest"] <= 100
            )
            need(
                c["done"] <= frame["first"] <= frame["end"] - 200
                and frame["end"] < (t + 1) * 1000
            )
            verified.append((block, frame["first"] - 1000 * t, frame["end"] - 1000 * t))
        need(len(verified) == (1 if fmt.startswith("plain") else 10))
        by[fmt] = {
            "qualified": 10,
            "onscreen": len(verified),
            "blocks": [r[0] for r in verified],
            "initialAndRefreshBytes": bytes_read,
            "bundlesAfterInitial": len(schedule),
            "lastFirstFrameMs": max(x[1] for x in verified),
            "lastConfirmationMs": max(x[2] for x in verified),
            "actions": dict(grants),
        }
    return by


def sensitivity():
    """One opportunity per phase. A real cart is assumed to supply the actual end.
    Offsets indicate scheduled inspection minus true start. Stop retries on success.
    """
    table = []
    scenarios = 0
    for every, length, offset, delay in product(
        (5, 10, 30, 60, 100), (1, 3, 5, 10, 30, 60, 100), (-3, -1, 0, 1, 3), (350, 1100)
    ):

        def hits(times, delay=delay, length=length):
            return any(0 <= x and x * 1000 + delay < length * 1000 for x in times)

        periodic = sum(hits([phase]) for phase in range(every))
        scheduled = hits([offset]) * every
        retry = hits([offset, offset + 1, offset + 3]) * every
        table.append([every, length, offset, delay, periodic, scheduled, retry])
        scenarios += every
    return {
        "fields": [
            "interval_s",
            "duration_s",
            "checkMinusStart_s",
            "render_ms",
            "fixed",
            "oneWake",
            "wakePlus1and3",
        ],
        "opportunitiesPerMethod": scenarios,
        "perAllPhases": table,
    }


def scale():
    """Exercise the stated input and watch limits with time boundaries and a replacement."""
    try:
        return _scale(None)
    except OSError as exc:
        if exc.errno not in (errno.ENOSPC, errno.EDQUOT):
            raise
        # Some installations cap per-user scratch space below the two snapshots.
        local = ROOT / "artifacts"
        return _scale(local if local.is_dir() and not local.is_symlink() else ROOT)


def _scale(directory):
    import tempfile

    with tempfile.TemporaryDirectory(dir=directory) as d:
        sell, own = Path(d) / "store", Path(d) / "local"
        head = "\t".join(live.HEADER) + "\n"
        prefix = b"".join(
            f"A{i}\t99000 KRW\t\t\tin_stock\tKR:::0 KRW\n".encode()
            for i in range(49000)
        )
        base = 2000000000

        def prices(value):
            return (
                head.encode()
                + prefix
                + b"".join(
                    f"B{i}\t99000 KRW\t{value} KRW\t{live.iso(base + i % 10)}/{live.iso(base + 10)}\tin_stock\tKR:::3000 KRW\n".encode()
                    for i in range(1000)
                )
            )

        sell.write_bytes(prices(90000))
        own.write_text(
            agent.encode(
                {"until": base + 12, "items": [[f"B{i}", 93000] for i in range(1000)]}
            )
        )
        t = base - 1
        reader = agent.Local(sell, own, lambda: t)

        def count():
            return len(json.loads(reader.read())["review"])

        need(count() == 0 and len(reader.cache[0]) == 50000)
        counts = []
        for t in range(base, base + 10):
            for _ in range(100):
                reader.read()
            counts.append(count())
        need(counts == list(range(100, 1001, 100)) and reader.loads == 1)
        replacement = own.with_name("new")
        replacement.write_bytes(prices(90001))
        replacement.replace(sell)
        need(count() == 0 and reader.loads == 2)
        t = base + 12
        need(json.loads(reader.read())["state"] == "stopped")
        return {
            "rows": 50000,
            "interests": 1000,
            "repeatReads": 1000,
            "activeBySecond": counts,
            "loadsBeforeAndAfterReplacement": [1, reader.loads],
            "aboveBudget": count(),
        }


def study():
    raw = TRACE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    after = FINAL.read_bytes()
    need(sha256(after).hexdigest() == REPEAT)
    original = aggregate(json.loads(raw), historical=True)
    repeated = aggregate(json.loads(after))
    need(
        all(
            all(
                original[f][k] == v[k]
                for k in (
                    "onscreen",
                    "blocks",
                    "actions",
                    "bundlesAfterInitial",
                    "initialAndRefreshBytes",
                )
            )
            for f, v in repeated.items()
        )
    )
    return {
        "trace": REPEAT,
        "wallClock": repeated,
        "beforeRaceFix": {"trace": PIN, "wallClock": original},
        "scenarios": sensitivity(),
        "bulkReplay": scale(),
    }


def check():
    data = study()
    need(data == json.loads(OUT.read_bytes()))
    return data


if __name__ == "__main__":
    result = check()
    print(
        "Connect OK",
        len(result["wallClock"]),
        result["scenarios"]["opportunitiesPerMethod"],
        result["bulkReplay"]["rows"],
    )
