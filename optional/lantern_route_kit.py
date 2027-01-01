"""Rebuild the regional guest price demonstration without a live store."""

import argparse

from tools import lantern_route_plugin as plugin
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_route_trial as trial

NAME = "OfferWatch-Route"
KIT = ROOT / "artifacts" / (NAME + ".zip")
HTML = ROOT / "artifacts" / (NAME + ".ko.html")


def build():
    record = trial.load()
    report = trial.metrics(record)
    samples = [row["public"][1][0] for row in record["rows"]]
    web = read("docs/lantern-route.ko.html")
    files = {
        "docs/lantern-route.ko.html": web,
        "START.ko.md": read("pilot/lantern-route.ko.md").replace(b"](../", b"]("),
        "sample.json": trial.canonical(samples),
        "lab.json": trial.canonical(report),
        plugin.ZIP.name: plugin.package(),
    }
    for name in (
        "route.py",
        "route.php",
        "route_cart.php",
        "route_demo.py",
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
