"""Build a portable exercise with no shop credentials or customer-level history."""

import argparse

from tools import lantern_route_plugin as plugin
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_flash_trial as trial

NAME = "OfferWatch-Flash"
KIT = ROOT / "artifacts" / (NAME + ".zip")
HTML = ROOT / "artifacts" / (NAME + ".ko.html")


def example(record):
    return {
        "initial": trial.seller.head(record["rows"][0]["full"][1][0]),
        "updates": [r["notice"][1] for r in record["rows"] if r["notice"][1]],
    }


def build():
    both = [trial.load(retry) for retry in (False, True)]
    reports = [trial.verify(d, bool(i)) for i, d in enumerate(both)]
    web = read("docs/lantern-flash.ko.html")
    setup = (
        read("pilot/lantern-route.ko.md")
        .decode()
        .split("## 일회용 WooCommerce에서 직접 확인하기", 1)[1]
        .split("\n5. ", 1)[0]
    )
    files = {
        "docs/lantern-flash.ko.html": web,
        "START.ko.md": read("pilot/lantern-flash.ko.md").replace(b"](../", b"]("),
        "pilot/lantern-route.ko.md": (
            "# 일회용 WooCommerce 설정" + setup.replace("OfferWatch-Route", NAME)
        ).encode(),
        "example.json": trial.canonical(example(both[1])),
        "lab.json": trial.canonical({"once": reports[0], "repeat": reports[1]}),
        plugin.ZIP.name: plugin.package(),
    }
    for name in (
        "flash.py",
        "flash_demo.py",
        "flash_publish.py",
        "flash_stream.py",
        "flash_watch.py",
        "route.py",
        "route.php",
        "route_cart.php",
        "tap.py",
        "peak.py",
        "bell.py",
        "tag_local.py",
    ):
        path = "tools/lantern_" + name
        files[path] = read(path)
    return web, archive(files, NAME)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = ap.parse_args()
    for p, content in zip((HTML, KIT), build(), strict=True):
        if args.write:
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(content)
        if args.check and p.read_bytes() != content:
            raise SystemExit("Regenerate " + p.name)
        print(p.name, len(content), "bytes")
