"""Build a no-network browser workbook and a self-contained merchant/agent replay."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read

from . import lantern_sparse as study
from . import lantern_sparse_wire as wire
from .lantern_porch_page import once

NAME = "OfferWatch-Sparse"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")


def data():
    observations = study.check(study.load())
    cards = {}
    for key, group in observations.items():
        cards[key] = {}
        for mode in study.PATHS:
            records = [
                {k: group[fmt + "_" + mode][k] for k in ("shown", "http", "contacts")}
                for fmt in ("html", "json")
            ]
            study.exact(*records)
            cards[key][mode] = records[0]
    raw = json.loads(wire.REPORT.read_bytes())
    study.require(
        hashlib.sha256(wire.encode(raw)).hexdigest() == wire.PIN, "Unexpected bytes"
    )
    public = {}
    for scenario, details in raw["summary"].items():
        public[scenario] = {}
        for method, record in details.items():
            public[scenario][method] = {
                field: record[field]
                for field in (
                    "origin",
                    "origin_bytes",
                    "edge_bytes",
                    "both_bytes",
                    "expected",
                    "on_time",
                    "late",
                    "missed",
                    "mismatch",
                )
            }
    sample = [
        read(f"examples/lantern/sparse-{part}.csv").decode().rstrip("\n")
        for part in ("before", "after")
    ] + ["lamp", "tea", "2"]
    return {"network": public, "carts": cards, "sample": sample}


DATA = ROOT / "docs/lantern-sparse-data.js"


def build():
    values = json.dumps(data(), separators=(",", ":"), sort_keys=True)
    intro = "window.sparseRecords = " + values + ";\n"
    script = intro + read("docs/lantern-sparse.js").decode()
    html = read("docs/lantern-sparse.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Invalid script")
    for path in ("lantern-sparse-data.js", "lantern-sparse.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        p: read(p)
        for p in (
            "tools/lantern_sparse.py",
            "tools/lantern_sparse_batch.py",
            "examples/lantern/sparse.py",
            "examples/lantern/sparse-before.csv",
            "examples/lantern/sparse-after.csv",
        )
    }
    files["START.ko.md"] = read("pilot/lantern-sparse.ko.md").replace(b"](../", b"](")
    files["docs/lantern-sparse.ko.html"] = web
    files["observations.json"] = (values + "\n").encode()
    return intro.encode(), web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, data in zip((DATA, HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if options.check and target.read_bytes() != data:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(data), "bytes")
