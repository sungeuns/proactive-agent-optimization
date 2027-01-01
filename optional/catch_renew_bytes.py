"""Measure sale evidence in complete paid lists. Offline, no watches or orders."""

import argparse
import csv
import gzip
import json
import zlib
from array import array
from collections import Counter
from pathlib import Path

from . import catch_renew_calendar as summer
from . import catch_renew_spacing as autumn

check = summer.check
FILE = summer.FILE.with_name("catch-renew-bytes.json")
PLAN = summer.PLAN.with_name("catch-renew-bytes-plan.ko.md")
PLAN_HASH = "21d2eaa2f5a28b27d6aa5ce7a90b87ae8aef4b0b769059e4a899f5b2e06ba1f8"
PAGES = FILE.with_name("catch-renew-bytes-pages.json")
PAGE_PIN = "4688a7ab02bf22dca2d1aeb94e81855d53abd866d82c565c6f399c8d7ae63ec3"
PIN = "83efdc79e574e72f066c98144088491f0a36c91295a336a72a4098c95cee0efd"
PANELS = {"calendar": summer, "spacing": autumn}
PREFIX = {"id": "", "prefix": "PRODUCT-00000000-"}
METHODS = ("current", "latest", "history")


def advance(history, quotes, index):
    """Keep observation index and actual price. Invalid and absent break earlier runs."""
    for key in list(history):
        if not quotes.get(key):
            del history[key]
    for key, quote in quotes.items():
        if quote < 0:
            if key not in history:
                history[key] = array("Q")
            history[key].extend((index, -quote))


def current(path, quotes):
    """Recover actual advertised regular prices, which signed discount quotes omit."""
    rows = {market: [] for market in summer.MARKETS}
    skipped = Counter()
    with path.open(encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        check(next(reader) == summer.source.HEADER)
        for app, cc, cur, reg, sale, pct, free in reader:
            check(app == str(int(app)))
            key = int(app) * 8 + summer.source.INDEX[cc]
            price = quotes[key]
            if not price:
                skipped[cc] += 1
                continue
            regular, unit = int(reg), int(sale)
            check(summer.model.quote(regular, unit) == price)
            rows[cc].append((app, regular, unit, key))
    check(sum(map(len, rows.values())) + sum(skipped.values()) == len(quotes))
    return rows, skipped


def evidence(rows, history, times):
    cells = []
    for app, regular, unit, key in sorted(rows):
        proof = []
        if unit < regular and key in history:
            seq = history[key]
            check(len(seq) % 2 == 0)
            for k in range(0, len(seq), 2):
                when = seq[k]
                check(when < len(times) - 1)
                left, right = times[when]
                check(left <= right < times[-1][0])
                proof.append((left, right, seq[k + 1]))
        cells.append((app, regular, unit, proof))
    return cells


def payload(clock, cells, mode, prefix):
    check(mode in METHODS)
    items = []
    for app, regular, unit, proof in cells:
        row = [prefix + app, regular, unit]
        if proof:
            check(unit < regular)
            if mode == "latest":
                row.extend(proof[-1])
            elif mode == "history":
                row.append(proof)
        items.append(row)
    return json.dumps([*clock, items], separators=(",", ":")).encode("ascii")


def measure(blob):
    compressed = gzip.compress(blob, compresslevel=6, mtime=0)
    check(gzip.decompress(compressed) == blob)
    return {"raw": len(blob), "gzip": len(compressed)}


def experiment(rows, skipped, history, times, paged=False):
    cells = evidence(rows, history, times)
    if paged:
        return {
            "pages": (len(cells) + 99) // 100,
            **{
                mode: summer.combine(
                    [
                        measure(payload(times[-1], cells[i : i + 100], mode, ""))
                        for i in range(0, len(cells), 100)
                    ]
                )
                for mode in METHODS
            },
        }
    return {
        "paid": len(cells),
        "excluded": skipped,
        "sales": sum(u < r for _, r, u, _ in cells),
        "with_prior": sum(bool(p) for *_, p in cells),
        "observations": sum(len(p) for *_, p in cells),
        **{
            key: {m: measure(payload(times[-1], cells, m, prefix)) for m in METHODS}
            for key, prefix in PREFIX.items()
        },
    }


def cuts(module, files):
    return sorted({b for a, b, s in module.windows(files)})


def panel(module, paged):
    files = module.metadata()
    chosen = cuts(module, files)
    result = {}
    audit = Counter(rows=0, invalid=0, repeated=0)
    history = {}
    times = []
    for index, meta in enumerate(files):
        times.append((summer.stamp(meta["start"]), summer.stamp(meta["end"])))
        quotes = summer.read(meta, audit, module.DATA)
        check(audit["repeated"] == 0)
        if index in chosen:
            rows, skipped = current(module.DATA / Path(meta["path"]).name, quotes)
            result[meta["start"]] = {
                cc: experiment(rows[cc], skipped[cc], history, times, paged)
                for cc in summer.MARKETS
            }
        advance(history, quotes, index)
    check(audit == json.loads(module.FILE.read_bytes())["audit"])
    return result


def replay(paged=False):
    return {
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "panels": {k: panel(m, paged) for k, m in PANELS.items()},
    }


def report(doc):
    check(summer.digest(PLAN) == PLAN_HASH)
    check(doc["panels"].keys() == PANELS.keys())
    totals = {}
    for key, module in PANELS.items():
        module.verify()
        files = module.metadata()
        records = doc["panels"][key]
        check(sorted(records) == [files[k]["start"] for k in cuts(module, files)])
        flat = []
        for block in records.values():
            check(sorted(block) == sorted(summer.MARKETS))
            for cell in block.values():
                check(cell["paid"] >= cell["sales"] >= cell["with_prior"] >= 0)
                check(cell["observations"] >= cell["with_prior"])
                for tag, pre in PREFIX.items():
                    r = cell[tag]
                    check(r.keys() == set(METHODS))
                    for mode in METHODS:
                        check(
                            r[mode]["raw"]
                            == cell["id"][mode]["raw"] + len(pre) * cell["paid"]
                        )
                        check(r[mode]["gzip"] > 0)
                    check(
                        r["current"]["raw"] <= r["latest"]["raw"] <= r["history"]["raw"]
                    )
                flat.append(cell)
        totals[key] = summer.combine(flat)
    return totals


def verify():
    check(summer.digest(FILE) == PIN)
    return report(json.loads(FILE.read_bytes()))


def verify_pages():
    verify()
    check(summer.digest(PAGES) == PAGE_PIN)
    doc = json.loads(PAGES.read_bytes())
    entire = json.loads(FILE.read_bytes())
    check(doc["zlib"] == entire["zlib"])
    check(doc["panels"].keys() == PANELS.keys())
    totals = {}
    for key, module in PANELS.items():
        items = doc["panels"][key]
        originals = entire["panels"][key]
        check(items.keys() == originals.keys())
        flat = []
        for file in module.metadata():
            if file["start"] not in items:
                continue
            when = file["start"]
            clock = (summer.stamp(when), summer.stamp(file["end"]))
            # Each split inserts another timestamp envelope and removes a comma.
            extra = len(payload(clock, [], "current", "")) - 1
            check(items[when].keys() == originals[when].keys())
            for market, cell in items[when].items():
                original = originals[when][market]
                check(0 < cell["pages"] == (original["paid"] + 99) // 100)
                for mode in METHODS:
                    check(
                        cell[mode]["raw"]
                        == original["id"][mode]["raw"] + extra * (cell["pages"] - 1)
                    )
                    check(cell[mode]["gzip"] > 0)
                flat.append(cell)
        totals[key] = summer.combine(flat)
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument(
        "--pages", action="store_true", help="Measure batches of up to 100 products."
    )
    args = parser.parse_args()
    out = verify_pages() if args.pages else verify()
    if args.replay:
        check(
            replay(args.pages)
            == json.loads((PAGES if args.pages else FILE).read_bytes())
        )
    print(json.dumps(out, sort_keys=True))
