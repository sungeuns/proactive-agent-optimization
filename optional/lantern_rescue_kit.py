"""Build a no-network browser workbook and a self-contained merchant/agent replay."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read

from . import lantern_rescue as study
from .lantern_porch_page import once

NAME = "OfferWatch-Rescue"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
EXAMPLES = ("current", "approval", "change", "unlimited-change", "unlimited-approval")
CSV = "open,close,hint,live,retry,stop"


def observations():
    doc = study.load()
    records = study.check(doc)
    result = {}
    for row in doc["rows"]:
        name = row["kind"]
        times = [e["tick"] for e in row["rounds"]]
        timer = {
            "now": row["start"],
            "fixed": row["origin"] + 13200,
            "until": row["before"]["end"] * 1000,
            "advice": row["plan"]["at"],
        }
        expected = {}
        for path in study.PATHS:
            for fmt in ("json", "html"):
                outcome = records[name][fmt + "_" + path]
                pair = [outcome["wake"], outcome["display"]]
                study.exact(expected.setdefault(path, pair), pair)
        # Windows are independent of notification, transport and consent.
        states = [e["probe"] is not None for e in row["rounds"]]
        result[name] = {
            "agent": {"timer": timer, "ticks": times},
            "store": states,
            "reference": expected,
        }
    return result


def sample(data):
    rows = [CSV]
    for case in data.values():

        def first(key, wanted=True, case=case):
            return next(
                (
                    i
                    for i, t in enumerate(case["agent"]["ticks"], 1)
                    if t[key] is wanted
                ),
                0,
            )

        start = case["store"].index(True) + 1 if any(case["store"]) else 0
        opts = case["agent"]["timer"]
        hint = (opts["advice"] - opts["fixed"]) // 6000 + 3 if opts["advice"] else 0
        rows.append(
            ",".join(
                map(
                    str,
                    [
                        start,
                        start + 1 if start else 0,
                        hint,
                        first("direct"),
                        first("replay"),
                        first("permitted", False),
                    ],
                )
            )
        )
    return "\n".join(rows)


def build():
    observed = observations()
    csv = sample(observed)
    html = read("docs/lantern-rescue.ko.html").decode()
    js = (
        read("docs/lantern-rescue.js").decode()
        + "\n"
        + read("docs/lantern-rescue-merchant.js").decode()
    )
    if "</script" in js.lower() or any(
        json.dumps(s) not in js for s in csv.splitlines()
    ):
        raise ValueError("Unexpected demo source")
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    html = once(html, '<script defer src="lantern-rescue.js"></script>', "")
    html = once(html, '<script defer src="lantern-rescue-merchant.js"></script>', "")
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + js + "</script>\n</body>").encode()
    files = {
        p: read(p)
        for p in (
            "tools/lantern_rescue.py",
            "tools/lantern_rescue_merchant.py",
            "examples/lantern/rescue.py",
            "pilot/lantern-rescue-merchant.ko.md",
            *("examples/lantern/rescue-" + k + ".csv" for k in EXAMPLES),
        )
    }
    files["START.ko.md"] = (
        read("pilot/lantern-rescue.ko.md")
        .replace(b"](../", b"](")
        .replace(b"](lantern-rescue-", b"](pilot/lantern-rescue-")
    )
    files["docs/lantern-rescue.ko.html"] = web
    files["observations.json"] = (json.dumps(observed, indent=2) + "\n").encode()
    files["rescue.csv"] = (csv + "\n").encode()
    return web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, data in zip((HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if options.check and target.read_bytes() != data:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(data), "bytes")
