"""Read the local sale page. An extracted row is never permission to notify."""

import argparse
import json
import re
import sys
from datetime import datetime
from html.parser import HTMLParser

if __package__:
    from . import offerwatch_renew_firstgrid as sell
elif __file__.endswith("offerwatch_renew_firstgrid_read.py"):
    import offerwatch_renew_firstgrid as sell
else:
    import Publish as sell

need = sell.need
LIMIT = 1_000_000


def unique(pairs):
    result = dict(pairs)
    need(len(result) == len(pairs))
    return result


def seconds(text):
    dt = datetime.fromisoformat(text)
    need(dt.tzinfo is not None and dt.microsecond == 0)
    return int(dt.timestamp())


def decimal(text):
    need(type(text) is str and re.fullmatch("[1-9][0-9]{0,14}", text))
    return int(text)


def from_graph(raw):
    data = json.loads(raw, object_pairs_hook=unique)
    need(set(data) == {"@context", "@graph"} and data["@context"] == sell.SCHEMA)
    rows = []
    for p in data["@graph"]:
        offer = p["offers"]
        r = {
            "id": decimal(p["productID"]),
            "sku": p["sku"],
            "name": p["name"],
            "price": decimal(offer["price"]),
            "stock": offer["availability"] == sell.SCHEMA + "/InStock",
            "start": seconds(offer["validFrom"]),
            "stop": seconds(offer["validThrough"]),
        }
        need(sell.product(r) == p)
        rows.append(r)
    return sell.checked(rows)


def visible(cells):
    title = [s for k, s in cells if k == "h2"]
    values = [s for k, s in cells if k == "p"]
    need(len(title) == 1 and len(values) == 3)
    r = {"name": title[0]}
    for value in values:
        if m := re.fullmatch(r"상품 번호 ([1-9]\d*) · SKU ([A-Za-z0-9_-]+)", value):
            r.update(id=decimal(m[1]), sku=m[2])
        elif m := re.fullmatch(r"행사 가격 ([1-9][0-9,]*)원 · (재고 있음|품절)", value):
            money = decimal(m[1].replace(",", ""))
            need(m[1] == f"{money:,}")
            r.update(price=money, stock=m[2] == "재고 있음")
        else:
            m = re.fullmatch(r"시작 (\S+) · 종료 (\S+)", value)
            need(m)
            r.update(start=seconds(m[1]), stop=seconds(m[2]))
    return r


class Reader(HTMLParser):
    """Scope visible fields to one article. Ignore neighboring markup and headings."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.cells = None
        self.scripts = []
        self.tag = None
        self.buffer = []
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            need(self.cells is None and dict(attrs) == {"type": "application/ld+json"})
            self.in_script = True
            self.scripts.append("")
        if tag == "article":
            need(self.cells is None and not attrs)
            self.cells = []
        elif self.cells is not None:
            need(not attrs)
            if tag in ("p", "h2"):
                need(self.tag is None)
                self.tag = tag
                self.buffer = []
            else:
                need(self.tag and tag in ("strong", "span", "time", "b", "em"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False
        if self.cells is None:
            return
        if tag == "article":
            need(self.tag is None)
            self.rows.append(self.cells)
            self.cells = None
        elif tag in ("p", "h2"):
            need(tag == self.tag)
            self.cells.append((tag, "".join(self.buffer).strip()))
            self.tag = None

    def handle_data(self, s):
        if self.in_script:
            self.scripts[-1] += s
        elif self.tag:
            self.buffer.append(s)
        elif self.cells is not None:
            need(not s.strip())


def read(raw, mode="both"):
    need(
        mode in ("plain", "linked", "both")
        and type(raw) is str
        and 0 < len(raw.encode()) <= LIMIT
    )
    reader = Reader()
    reader.feed(raw)
    reader.close()
    need(
        reader.cells is None
        and not reader.in_script
        and raw.rstrip().endswith("</html>")
    )
    if mode != "linked":
        text = sell.checked([visible(c) for c in reader.rows])
        if mode == "plain":
            return text
    need(len(reader.scripts) == 1)
    graph = from_graph(reader.scripts[0])
    if mode == "both":
        need(graph == text)
    return graph


def candidates(rows, watch, now):
    need(type(now) is int and now > 0)
    need(type(watch) is list and len(watch) <= 100)
    enrolled = {}
    for item in watch:
        need(
            type(item) is dict and set(item) == {"id", "sku", "cap", "prior", "enabled"}
        )
        need(type(item["enabled"]) is bool and type(item["sku"]) is str)
        need(all(type(item[k]) is int and item[k] > 0 for k in ("id", "cap", "prior")))
        need(item["id"] not in enrolled)
        enrolled[item["id"]] = item
    ask = []
    for row in sell.checked(rows):
        w = enrolled.get(row["id"])
        if w is not None:
            need(w["sku"] == row["sku"])
            if (
                w["enabled"]
                and row["stock"]
                and row["start"] <= now < row["stop"]
                and row["price"] <= w["cap"] < w["prior"]
            ):
                ask.append(row["id"])
    return ask


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("plain", "linked", "both"), default="both")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        rows = read(raw.decode(), args.mode)
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
        OSError,
    ):
        raise SystemExit("Hold. Missing or inconsistent list.")
    print(json.dumps(rows, ensure_ascii=False))


if __name__ == "__main__":
    main()
