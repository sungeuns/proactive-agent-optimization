"""Rebuild the local guest price demonstration without a live store."""

import argparse

from tools import lantern_tap_plugin as plugin
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_guest_panel as panel
from . import lantern_guest_trial as trial

NAME = "OfferWatch-Guest"
KIT = ROOT / "artifacts" / (NAME + ".zip")
HTML = ROOT / "artifacts" / (NAME + ".ko.html")


def samples():
    rows = []
    for row in trial.load("sequence")["rows"]:
        msg = row["event"]["notice"]
        if not msg:
            continue
        arm = row["public"]
        proof = None
        if arm["proofs"]:
            proof = {
                k: arm["proofs"][0][1][k]
                for k in ("at", "end", "cart", "rev", "series")
            }
        rows.append(
            [
                arm["stop"],
                {"event": msg, "profile": "KR-04524-guest-1", "sample": proof},
            ]
        )
    return rows


def build():
    report = trial.results()
    historic = panel.verify()
    web = read("docs/lantern-guest.ko.html")
    files = {
        "docs/lantern-guest.ko.html": web,
        "START.ko.md": read("pilot/lantern-guest.ko.md").replace(b"](../", b"]("),
        "guest-sample.json": trial.canonical(samples()),
        "lab.json": trial.canonical(report),
        "history.json": trial.canonical(historic),
        plugin.ZIP.name: plugin.package(),
    }
    for name in (
        "guest.py",
        "guest.php",
        "guest_demo.py",
        "tap.py",
        "tap_watch.py",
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
