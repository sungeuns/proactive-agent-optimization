"""CheckEnd. Local WooCommerce inspection and scope-preserving host calculations."""

import sys
import zipfile
from html.parser import HTMLParser

from tools import offerwatch_catch_batch as reader
from tools import offerwatch_catch_batch_order as order
from tools import offerwatch_catch_batch_split as buckets

w, need = reader.w, reader.need


class Scripts(HTMLParser):
    """Find one independently inspectable Product block. Never load page resources."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.take = False
        self.blocks = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ("template", "noscript", "textarea", "title"):
            self.hidden.append(tag)
        if tag == "script" and not self.hidden:
            kinds = [v for k, v in attrs if k == "type"]
            need(len(kinds) <= 1)
            self.take = kinds == ["application/ld+json"]
            if self.take:
                need(all(k != "src" for k, _ in attrs))
                self.blocks.append([])

    def handle_data(self, data):
        if self.take:
            self.blocks[-1].append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.take = False
        if tag in ("template", "noscript", "textarea", "title"):
            need(self.hidden and self.hidden.pop() == tag)


def native_block(raw):
    """Woo repeats the very same Schema.org context for each @graph member."""
    need(type(raw) is bytes and 0 < len(raw) <= 131072)
    text = raw.decode("utf8").strip()
    if text.startswith("<"):
        script = reader.SCRIPT.fullmatch(text)
        need(script)
        text = script[1]
    obj = w.read(text.encode())
    need(type(obj) is dict)
    if "@graph" in obj:
        need(type(obj["@graph"]) is list)
        for member in obj["@graph"]:
            need(type(member) is dict)
            if "@context" in member:
                need(member["@context"] == obj["@context"])
                del member["@context"]
    return w.encode(obj).encode()


def review(raw, **fields):
    try:
        return reader.review(native_block(raw), **fields)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return {"status": "hold"}


def audit(raw, sku):
    need(type(raw) is bytes and 0 < len(raw) <= 2 * 1024 * 1024)
    parser = Scripts()
    parser.feed(raw.decode("utf8"))
    parser.close()
    need(not parser.take and not parser.hidden and 1 <= len(parser.blocks) <= 32)
    candidates = []
    for block in parser.blocks:
        text = "".join(block).encode()
        node = w.read(text)
        need(type(node) is dict)
        graph = node.get("@graph", [node])
        need(type(graph) is list and all(type(child) is dict for child in graph))
        for child in graph:
            kind = child.get("@type")
            need(type(kind) is str)
            if kind in ("Product", "ProductGroup"):
                candidates.append(text)
    need(len(candidates) == 1)
    return reader.product(native_block(candidates[0]), sku)


def execute(args, source):
    if args == ["demo"]:
        return reader.demo()
    if args == ["example"]:
        with zipfile.ZipFile(sys.argv[0]) as bundle:
            return w.read(bundle.read("sample.json"))[0]
    if len(args) == 2 and args[0] in ("page", "inspect"):
        if args[0] == "page":
            return audit(source.read(2 * 1024 * 1024 + 1), args[1])
        return reader.product(native_block(source.read(131073)), args[1])
    need(args in (["review"], ["split"], ["rotate"]))
    item = w.read(source.read(131073))
    if args == ["review"]:
        w.fields(
            item,
            "raw",
            "sku",
            "url",
            "bill",
            "verified",
            "guard",
            "observed_ms",
            "now_ms",
        )
        raw = item.pop("raw")
        need(type(raw) is str)
        return review(raw.encode(), **item)
    if args == ["split"]:
        w.fields(item, "skus", "visits")
        groups = buckets.split(item["skus"], item["visits"])
        return [
            {"skus": group, "path": buckets.catalog.path(group)} for group in groups
        ]
    w.fields(item, "skus", "after")
    if item["skus"]:
        buckets.catalog.scope(item["skus"])
    return order.rotate(item["skus"], item["after"])


def main():
    try:
        output = execute(sys.argv[1:], sys.stdin.buffer)
        print(w.encode(output))
        return 2 if output == {"status": "hold"} else 0
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        AssertionError,
        OSError,
        zipfile.BadZipFile,
    ):
        print(w.encode({"status": "hold"}))
        return 2
