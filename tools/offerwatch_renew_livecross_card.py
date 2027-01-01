"""Export a fixed public segment for an offline, paired HTML and JSON trial."""

import csv
import io
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

if __package__:
    from . import offerwatch_renew_livecross_replay as replay
else:
    replay = SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name("replay.py")))
    )

need = replay.need


def evidence(start, prices):
    current = prices[-1]
    points = []
    if current is not None:
        maximum = current
        for i in range(len(prices) - 2, -1, -1):
            amount = prices[i]
            if amount is None:
                break
            if amount > maximum:
                points.append([start + i, amount])
                maximum = amount
    return [current, points]


def lookup(item, cap):
    current, points = item
    if current is not None and current <= cap:
        for revision, amount in points:
            if amount > cap:
                return revision + 1
    return None


def make(start, columns):
    need(type(start) is int and 0 < start <= 4096 and 1 <= len(columns) <= 64)
    n = len(columns[0])
    need(2 <= n <= 129 and start + n - 1 <= 4096)
    for seq in columns:
        need(
            len(seq) == n
            and all(v is None or type(v) is int and 0 < v <= 3000000000 for v in seq)
        )
    return [start, start + n - 1, [evidence(start, v) for v in columns]]


def pack(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()


def render(data, kind):
    if kind == "json":
        return pack(data)
    need(kind == "html")
    first, last, items = data
    table = ET.Element("table", {"data-from": str(first), "data-to": str(last)})
    ET.SubElement(table, "caption").text = "OfferWatch · 배송비 포함 원화"
    tr = ET.SubElement(ET.SubElement(table, "thead"), "tr")
    for label in ("상품 순번", "현재가", "판과 이전 금액"):
        ET.SubElement(tr, "th").text = label
    body = ET.SubElement(table, "tbody")
    for i, (current, points) in enumerate(items, 1):
        tr = ET.SubElement(body, "tr")
        ET.SubElement(tr, "th").text = str(i)
        ET.SubElement(tr, "td").text = "미확인" if current is None else str(current)
        cell = ET.SubElement(tr, "td")
        for revision, value in points:
            ET.SubElement(
                cell, "span", {"data-revision": str(revision)}
            ).text = f"{revision}판 {value}원 "
    return ET.tostring(table, encoding="utf-8", short_empty_elements=False)


def local_roundtrip(raw, kind):
    """Read only the tiny table generated here. No general web or agent ingestion."""
    if kind == "json":
        return json.loads(raw)
    tree = ET.fromstring(raw)
    items = []
    for i, row in enumerate(tree.findall("tbody/tr"), 1):
        need(row[0].text == str(i))
        current = row[1].text
        points = []
        for span in row[2]:
            revision = int(span.attrib["data-revision"])
            value = int(span.text.split()[1][:-1])
            points.append([revision, value])
        items.append([None if current == "미확인" else int(current), points])
    decoded = [int(tree.attrib["data-from"]), int(tree.attrib["data-to"]), items]
    need(render(decoded, kind) == raw)
    return decoded


def columns(raw):
    first, _ = replay.parse(raw)
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    next(rows)
    return [first, [int(r[2]) if r[2] else None for r in rows]]


def example(raw, start, end, kind):
    cols = columns(raw)
    need(1 <= start < end <= len(cols[0]))
    return render(make(start, [c[start - 1 : end] for c in cols]), kind)


if __name__ == "__main__":
    try:
        path, a, b, kind = sys.argv[1:]
        with Path(path).open("rb") as f:
            raw = example(
                f.read(replay.LIMIT + 1), replay.number(a), replay.number(b), kind
            )
        sys.stdout.buffer.write(raw + b"\n")
    except (OSError, ValueError, csv.Error):
        sys.exit("Check file, public start and end revisions, and html or json.")
