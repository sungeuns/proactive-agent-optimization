"""Local body ceilings on the final live seller responses. No display claims."""

import gzip
import html
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstgrid as trial
from .catch_renew_firstgrid_resume import pages

ROOT = trial.ROOT
arms = trial.arms
reader = arms.reader
need = trial.need
SLABS = (512, 1024, 2048, 4096, 8192, 16384)
OUT = ROOT / "results/catch-renew-firstgrid-bytes.json"
TRACE = OUT.parent / "measured" / OUT.name
PLAN = ROOT / "research/catch-renew-firstgrid-bytes-plan.ko.md"
LIVE = Path(__file__).with_name("catch_renew_firstgrid_bytes_live.py")
RUN = Path(__file__).with_name("catch_renew_firstgrid_bytes_run.sh")
PIN = "874f57db11109ae6aca0593f89c1efb794f98db7d519b9bcd578c6f452afaf56"


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            LIVE,
            RUN,
            trial.RAW,
            Path(pages.__file__),
            Path(reader.__file__),
            Path(reader.sell.__file__),
        )
    }


def small(raw):
    marker = re.search(
        r"<p>UTC (\d{4}-\d\d-\d\d) · " + re.escape(pages.LABELS) + r"</p>\n", raw
    )
    need(marker)
    date = marker[1] + "T"
    rows = []
    for line in raw[marker.end() :].splitlines()[:-1]:
        need(line.startswith("<p>") and line.endswith("</p>"))
        code, sku, amount, stock, start, stop, name = line[3:-4].split(" · ", 6)
        need(stock in ("있음", "품절") and amount.endswith("원"))
        rows.append(
            {
                "id": reader.decimal(code),
                "sku": sku,
                "name": html.unescape(name),
                "price": reader.decimal(amount[:-1].replace(",", "")),
                "stock": stock == "있음",
                "start": reader.seconds(date + start + "Z"),
                "stop": reader.seconds(date + stop + "Z"),
            }
        )
    need(pages.compact(rows) == raw)
    return rows


def docs(t):
    rows = t["sale"]["rows"]
    return arms.snapshot(rows, t["api"]) | {
        "json": reader.sell.graph(rows),
        "short": pages.compact(rows),
    }


def bodies():
    raw = trial.RAW.read_bytes()
    need(sha256(raw).hexdigest() == trial.PIN)
    for shop in json.loads(raw)["stores"]:
        for t in shop["trials"]:
            if t["kind"] == "off":
                continue
            for name, text in docs(t).items():
                for encoding in ("identity", "gzip"):
                    yield t, name, text, encoding


def read_item(t, name, text):
    if name == "short":
        rows = small(text)
    elif name == "json":
        rows = reader.from_graph(text)
    elif name == "api":
        rows = arms.native(text, t["base"])
    else:
        rows = reader.read(text, {"both": "both", "graph": "linked"}.get(name, "plain"))
    expected = t["sale"]["rows"]
    need(rows == (expected[:1] if name == "one" else expected))
    watch = arms.watches(t["base"], t["kind"])
    chosen = reader.candidates(rows, watch, t["start"] // 1000)
    need(chosen == t["decisions"]["one" if name == "one" else "html"]["candidates"])
    return chosen


def payload(raw, encoding):
    return gzip.compress(raw, compresslevel=9, mtime=0) if encoding == "gzip" else raw


def observation(t, name, encoding, wire):
    clear = gzip.decompress(wire) if encoding == "gzip" else wire
    text = clear.decode()
    chosen = read_item(t, name, text)
    return [name, encoding, len(wire), sha256(clear).hexdigest(), chosen]


def evaluate(data):
    need(sources() == data["sources"])
    table = {}
    for args, record in zip(bodies(), data["http"], strict=True):
        t, name, text, encoding = args
        wire = payload(text.encode(), encoding)
        need(record == observation(t, name, encoding, wire))
        row = table.setdefault(encoding, {}).setdefault(name, Counter())
        row["bytes"] += record[2]
        row["reads"] += 1
        row["maximum"] = max(row["maximum"], record[2])
        if t["kind"] == "sale":
            row["opportunities"] += 1
            for cap in SLABS:
                row[str(cap)] += int(record[2] <= cap and len(record[-1]) == 1)
        elif record[-1]:
            row["otherCandidates"] += 1
    for by_mode in table.values():
        for k, v in by_mode.items():
            need(
                v["reads"] == 34
                and v["opportunities"] == 24
                and v["16384"] == (1 if k == "one" else 24)
            )
    return {"trace": PIN, "calls": len(data["http"]), "modes": table}


def replay():
    raw = TRACE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return evaluate(json.loads(raw))


def check():
    result = replay()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["modes"]["gzip"]))
