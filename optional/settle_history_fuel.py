"""Public fuel reporting times at three resolutions, without carrying labels across gaps."""

import hashlib
import json
from collections import Counter, defaultdict
from xml.etree import ElementTree
from zipfile import ZipFile

from optional import station_history as fuel

REPORT = fuel.REPORT.with_name("settle-history-fuel.json")
EXPECTED = "6161ff60898793f5c227a1c6fa1ecd091e4956b616e32d77e3e517b760d1ea5f"
RESOLUTIONS = {"second": 1, "minute": 60, "day": 86400}


def changes(points, stats):
    cells = defaultdict(dict)
    for product, stamp, value in points:
        stats["rows"] += 1
        if not 0 <= stamp < 365 * 86400:
            stats["outside"] += 1
            continue
        prev = cells[product].get(stamp)
        if prev is not None:
            stats["repeated_label"] += 1
            if prev != value:
                value = -1
        cells[product][stamp] = value
    for product, row in cells.items():
        last = None
        for stamp, value in sorted(row.items()):
            stats["cells"] += 1
            if value <= 0:
                stats["conflict" if value < 0 else "zero"] += 1
                last = None
                continue
            if last is None:
                stats["initial"] += 1
            elif value == last:
                stats["same"] += 1
            else:
                stats["different"] += 1
                yield product, stamp
            last = value


def bins(events, seconds):
    grouped = defaultdict(set)
    for product, stamp in events:
        grouped[stamp // seconds].add(product)
    return Counter(len(x) for x in grouped.values())


def replay():
    with fuel.ARCHIVE.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != fuel.DIGEST:
            raise ValueError("French price archive changed")
    stats = Counter()
    counts = {name: Counter() for name in RESOLUTIONS}
    seen = set()
    with ZipFile(fuel.ARCHIVE) as z, z.open("PrixCarburants_annuel_2025.xml") as src:
        for _, site in ElementTree.iterparse(src):
            if site.tag != "pdv":
                continue
            code = site.attrib["id"]
            if code in seen:
                raise ValueError("Duplicate station")
            seen.add(code)
            stats["empty_tags"] += sum(not row.attrib for row in site.findall("prix"))
            points = (
                (
                    int(row.attrib["id"]),
                    fuel.instant(row.attrib["maj"]),
                    fuel.amount(row.attrib["valeur"]),
                )
                for row in site.findall("prix")
                if row.attrib
            )
            events = list(changes(points, stats))
            stats["active"] += bool(events)
            stats["sites"] += 1
            for name, unit in RESOLUTIONS.items():
                counts[name].update(bins(events, unit))
            site.clear()
    return {
        "sha256": fuel.DIGEST,
        "total": stats,
        "widths": {
            k: {str(n): v for n, v in sorted(arr.items())} for k, arr in counts.items()
        },
    }


def verify(data):
    stats = Counter(data["total"])
    if not (
        data["sha256"] == fuel.DIGEST
        and stats["sites"] == 14420
        and stats["rows"] == stats["outside"] + stats["cells"] + stats["repeated_label"]
        and stats["cells"]
        == sum(stats[x] for x in ("different", "same", "initial", "zero", "conflict"))
    ):
        raise ValueError("fuel totals")
    last = stats["different"]
    for name in RESOLUTIONS:
        hist = data["widths"][name]
        count = sum(hist.values())
        if (
            count > last
            or sum(int(k) * n for k, n in hist.items()) > stats["different"]
        ):
            raise ValueError("fuel batches")
        last = count
    if (
        sum(int(k) * n for k, n in data["widths"]["second"].items())
        != stats["different"]
    ):
        raise ValueError("seconds")


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser()
    cli.add_argument("--save", action="store_true")
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    data = replay() if args.save or args.replay else json.loads(REPORT.read_bytes())
    verify(data)
    if args.save:
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    digest = hashlib.sha256(REPORT.read_bytes()).hexdigest()
    if not args.save and (
        digest != EXPECTED or json.loads(REPORT.read_bytes()) != data
    ):
        raise ValueError("fuel control changed")
    print(digest, data)
