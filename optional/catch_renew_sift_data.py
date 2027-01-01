"""One confirmation after explicit interest. No network, orders, or publication of raw prices."""

import argparse
import csv
import io
import json
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

from . import catch_renew_changepass_data as data

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-sift-data-plan.ko.md"
PLAN_SHA = "3707265bac232b6e21365d74077b1d41767735b07107b136cdeb88606f18e1a3"
OUT = ROOT / "results/catch-renew-sift-data.json"
PIN = "73a3aa9ef3d24c6b39f0de1cedb31951bccf3887812f5ee7c9dc4cad2ebffd47"
SIZES = (10, 100, 1000)
BUDGETS = (80, 50)
WIDTHS = (8, 22)


def need(ok):
    if not ok:
        raise ValueError("Sift history evidence mismatch")


def digital(folder, meta):
    """Read a local archive directly into RAM or a verified original CSV."""
    name = Path(meta["path"]).name
    path = folder / "renew-spacing" / name
    if path.is_file():
        blob = io.BytesIO(path.read_bytes())
    else:
        from tools.offerwatch_local_archive import BASE, verify

        need(folder == BASE)

        blob = io.BytesIO()
        pack = folder / "local-archive-v1/renew-spacing" / (name + ".pack")
        verify(pack, "renew-spacing/" + name, blob)
        blob.seek(0)
    need(len(blob.getbuffer()) == meta["size"])
    need(sha256(blob.getbuffer()).hexdigest() == meta["sha256"])
    panel = {}
    reader = csv.reader(io.TextIOWrapper(blob, encoding="utf-8", newline=""))
    need(next(reader) == data.steam.earlier.source.HEADER)
    for key, market, *fields in reader:
        if market != "us":
            continue
        need(key.isascii() and key.isdecimal() and int(key) > 0)
        offer = data.digital_quote(*fields)
        if offer == data.UNKNOWN or key in panel:
            panel[key] = None
        else:
            panel[key] = int.from_bytes(offer[:4], "little"), bool(offer[-1])
    return panel


def grocery(folder, meta):
    from compression import zstd

    source = (folder / "renew-external" / meta["file"]).read_bytes()
    need(len(source) == meta["length"] and sha256(source).hexdigest() == meta["sha256"])
    limit = 48 * 1024**2
    raw = zstd.ZstdDecompressor().decompress(source, max_length=limit)
    need(len(raw) < limit)
    panel = {}
    for line in raw.split(b"\n")[:-1]:
        row = json.loads(line)
        if row["store"] != 1002:
            continue
        key = row["productId"]
        need(type(key) is str and key)
        kind = data.wool.classify(row)
        if kind not in ("normal", "discount") or key in panel:
            panel[key] = None
        else:
            panel[key] = row["price"], kind == "discount"
    need(len(panel) == meta["rows"])
    return panel


def enroll(first, market):
    """Construct every list from the starting snapshot alone."""
    pool = [key for key, row in first.items() if row and not row[1]]
    pool.sort(key=lambda key: sha256(f"Sift/{market}/{key}".encode()).digest())
    return pool, pool[: len(pool) // max(SIZES) * max(SIZES)]


def drops(panels, key):
    last = panels[0][key]
    events = []
    for t in range(1, len(panels)):
        row = panels[t].get(key)
        if last and row and row[1] and row[0] < last[0]:
            events.append((t, row[0]))
        last = row
    return events


def score(panels, keys, sizes=SIZES):
    """One batched publication per observation. Never order products within a batch."""
    events = [drops(panels, k) for k in keys]
    end = len(panels)
    first = [ev[0][0] if ev else end for ev in events]
    out = {
        "enrolled": len(keys),
        "signals": sum(map(len, events)),
        "idReads": sum(t < end for t in first),
        "budgets": {},
    }
    for pct in BUDGETS:
        target = []
        delayed = censored = 0
        for k, ev in zip(keys, events, strict=True):
            cap = panels[0][k][0] * pct // 100
            t = next((i for i, price in ev if price <= cap), end)
            target.append(t)
            if t == end - 1:
                censored += 1
            elif t < end - 1:
                later = panels[t + 1].get(k)
                if later and later[1] and later[0] <= cap:
                    delayed += 1
        eligible = sum(t < end for t in target)
        matched = sum(a == t < end for a, t in zip(first, target, strict=True))
        row = {
            "eligible": eligible,
            "idHits": matched,
            "nextStillValid": delayed,
            "lastSnapshot": censored,
            "lists": {},
        }
        for size in sizes:
            need(len(keys) % size == 0)
            reads = immediate = other = over = 0
            for start in range(0, len(keys), size):
                stop = start + size
                tick = min(first[start:stop])
                if tick == end:
                    continue
                reads += size
                for i in range(start, stop):
                    if target[i] == end:
                        continue
                    if tick == target[i]:
                        immediate += 1
                    elif first[i] == tick:
                        over += 1
                    else:
                        other += 1
            row["lists"][str(size)] = {
                "reads": reads,
                "hits": immediate,
                "otherFirst": other,
                "sameOver": over,
            }
        out["budgets"][str(pct)] = row
    return out


def window(panels, market, first):
    pool, keys = enroll(panels[0], market)
    return {"first": first, "pool": len(pool), **score(panels, keys)}


def metadata():
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    inputs = {market: data.entries(market) for market in ("steam", "wool")}
    need(len(inputs["steam"]) == 66 and len(inputs["wool"]) == 22)
    for rows in inputs.values():
        need(all(a["end"] < b["start"] for a, b in pairwise(rows)))
    return inputs


def replay(folder):
    folder = folder.resolve()
    result = {"plan": PLAN_SHA, "markets": {}}
    for market, files in metadata().items():
        source = digital if market == "steam" else grocery
        rows = {str(w): [] for w in WIDTHS}
        recent = []
        for i, meta in enumerate(files, 1):
            recent.append(source(folder, meta))
            if len(recent) > max(WIDTHS):
                recent.pop(0)
            for w in WIDTHS:
                if i % w == 0:
                    rows[str(w)].append(window(recent[-w:], market, i - w))
        result["markets"][market] = {
            "files": len(files),
            "inputDigest": data.digest(data.encode(files)),
            "windows": rows,
        }
    return result


def check(doc):
    need(doc["plan"] == PLAN_SHA)
    for market, files in metadata().items():
        source = doc["markets"][market]
        need(
            source["files"] == len(files)
            and source["inputDigest"] == data.digest(data.encode(files))
        )
        for width in WIDTHS:
            rows = source["windows"][str(width)]
            need(len(rows) == len(files) // width)
            for i, row in enumerate(rows):
                need(row["first"] == i * width)
                n = row["enrolled"]
                need(n == row["pool"] // max(SIZES) * max(SIZES) and n > 0)
                need(0 <= row["idReads"] <= n)
                need(row["idReads"] <= row["signals"] <= row["idReads"] * (width - 1))
                prev = None
                for pct in BUDGETS:
                    b = row["budgets"][str(pct)]
                    eligible = b["eligible"]
                    need(0 <= b["idHits"] <= eligible <= row["idReads"])
                    need(
                        0
                        <= b["nextStillValid"]
                        <= eligible - b["lastSnapshot"]
                        <= eligible
                    )
                    reads = row["idReads"]
                    hits = b["idHits"]
                    for size in SIZES:
                        k = str(size)
                        x = b["lists"][k]
                        need(reads <= x["reads"] <= n and x["reads"] % size == 0)
                        need(
                            0 <= x["hits"] <= hits
                            and 0 <= x["sameOver"] <= eligible - b["idHits"]
                        )
                        need(x["hits"] + x["sameOver"] + x["otherFirst"] == eligible)
                        reads, hits = x["reads"], x["hits"]
                        if prev is not None:
                            need(
                                prev["eligible"] >= eligible
                                and prev["idHits"] >= b["idHits"]
                            )
                            need(
                                prev["lists"][k]["reads"] == reads
                                and prev["lists"][k]["hits"] >= hits
                            )
                    prev = b


def summary(rows, pct, size):
    """Sum disjoint cohorts. Never combine markets or overlapping window lengths."""
    rule = [r["budgets"][str(pct)] for r in rows]
    lists = [r["lists"][str(size)] for r in rule]
    return {
        **{k: sum(r[k] for r in rows) for k in ("enrolled", "idReads")},
        **{
            k: sum(r[k] for r in rule)
            for k in ("eligible", "idHits", "nextStillValid", "lastSnapshot")
        },
        **{
            k: sum(r[k] for r in lists)
            for k in ("reads", "hits", "otherFirst", "sameOver")
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", type=Path, help="Also reproduce from archived inputs (Python 3.14)"
    )
    folder = parser.parse_args().raw
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    check(doc)
    if folder is not None:
        need(replay(folder) == doc)
    for market, source in doc["markets"].items():
        for width, rows in source["windows"].items():
            for pct in BUDGETS:
                for size in SIZES:
                    print(
                        market, width, pct, size, json.dumps(summary(rows, pct, size))
                    )
    print(
        "Verified Sift aggregates"
        if folder is None
        else "Reproduced Sift aggregates from source"
    )


if __name__ == "__main__":
    main()
