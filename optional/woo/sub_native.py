"""Read only the pinned publisher plugin in the offline WooCommerce fixture."""

import argparse
import hashlib
import importlib.util
import json
import shutil
import zipfile
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from . import runtime
from .basket_store import insert

OUT = runtime.ROOT / "results/sub-native.json"
PLUGIN = runtime.ROOT / "artifacts/pubsubhubbub.4.1.1.zip"
SHA = "5beac7ca98ad12e47861bcb4467a7f3a8d4b4eb259948011d378d45ff4ded311"
MANIFEST = "922320a3cfed345dd5269c419458a78407a279bf97abefd85d4998c5993936a9"
STEPS = [
    "initial",
    "new_item",
    "price",
    "restore",
    "out",
    "back",
    "description",
    "new_coupon",
    "coupon",
    "delivery",
    "delivery_restore",
    "coupon_restore",
    "article",
    "edit",
    "comment",
    "review",
    "notice",
    "correct",
]
ROUTES = [("product", "html"), ("article", "html")] + [
    (scope, fmt)
    for scope in ("site", "catalog", "comments", "reviews")
    for fmt in ("rss2", "atom")
]


def install(dest):
    runtime.unpack(dest)
    with PLUGIN.open("rb") as fp:
        if hashlib.sha256(fp.read()).hexdigest() != SHA:
            raise ValueError("Unexpected publisher archive")
        fp.seek(0)
        with zipfile.ZipFile(fp) as z:
            manifest = {
                name.removeprefix("pubsubhubbub/"): hashlib.sha256(
                    z.read(name)
                ).hexdigest()
                for name in z.namelist()
                if not name.endswith("/")
            }
            blob = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            if len(manifest) != 13 or hashlib.sha256(blob).hexdigest() != MANIFEST:
                raise ValueError("WordPress.org checksums differ")
            z.extractall(dest / "wordpress/wp-content/plugins")


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("sub_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    private.unpack = install
    with TemporaryDirectory(prefix="ow-sub-") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "rest", "patch", "sub_native"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        (dest / "bootstrap.php").write_text(
            insert(
                (runtime.HERE / "bootstrap.php").read_text(),
                "if ($role==='rest') {",
                """if ($role==='sub') {
    require __DIR__.'/sub_native.php';
    ow_reply(sn_run($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask


class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            self.links.append(dict(attrs))


def discover(ask):
    pages = {}
    for scope, fmt in ROUTES:
        key = scope + "_" + fmt
        print(key, end=" ", flush=True)
        result = ask("sub", op="read", scope=scope, format=fmt)
        body = result.pop("body")
        if fmt == "html":
            parser = Head()
            parser.feed(body)
            links = parser.links
        else:
            root = ElementTree.fromstring(body)
            parent = root if fmt == "atom" else root.find("channel")
            links = [
                element.attrib
                for element in parent.findall("{http://www.w3.org/2005/Atom}link")
            ]
        for kind in ("self", "hub"):
            result[kind] = [e["href"] for e in links if e.get("rel") == kind]
        pages[key] = result
        print(result, flush=True)
    return pages


def run():
    with lab() as ask:
        lamp = ask("seed", items=[{"sku": "LAMP", "price": 110000}])["ids"]["LAMP"]
        before = discover(ask)
        plugin = ask("sub", op="enable")
        after = discover(ask)
        rows = []
        for op in STEPS:
            print(op, end=" ", flush=True)
            step = ask("sub", op=op)
            cart = ask("rest", id=lamp, coupon="save10")
            rows.append({"op": op, "cart": cart, **step})
            print(
                step["actions"],
                step["blocked"],
                cart["status"],
                cart["total"],
                flush=True,
            )
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "plugin": plugin,
            "sha256": SHA,
            "manifest": MANIFEST,
            "before": before,
            "after": after,
            "rows": rows,
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    for flag in ("measure", "verify"):
        mode.add_argument("--" + flag, action="store_true")
    args = cli.parse_args()
    trace = run()
    raw = json.dumps(trace, separators=(",", ":"), sort_keys=True) + "\n"
    if args.measure:
        with OUT.open("x") as target:
            target.write(raw)
    elif OUT.read_text() != raw:
        raise ValueError("Changed publisher result")
