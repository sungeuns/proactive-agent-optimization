"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_catchup_local as local
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_catchup_cost as cost
from . import lantern_catchup_follow as follow
from . import lantern_catchup_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Catchup"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-catchup-data.js"


def events_for(doc):
    events = []
    for t, item in enumerate(doc["cases"][0]["stages"]):
        events.append(
            {
                "sku": item["branch"],
                "gap": trial.GAPS[t],
                "fault": trial.FAULTS[t],
                "route": item["receipts"]["resume"][2],
                "start": item["prior"][0],
                "end": item["commits"][-1][1],
                "returns": [v[0] for v in item["commits"]],
                "calls": {k: len(r[1]) for k, r in item["receipts"].items()},
            }
        )
    return events


def data():
    doc = trial.load()
    stats = trial.verify(doc)
    actual, healthy = cost.totals(doc)
    guarded = follow.load()
    follow_stats, follow_cost = follow.compare(doc, guarded)
    return {
        "follow": {
            "scores": follow_stats,
            "actual": follow_cost,
            "events": events_for(guarded),
        },
        "scores": stats,
        "keys": trial.MODES,
        "events": events_for(doc),
        "actual": actual,
        "healthy": {str(k): v for k, v in healthy.items()},
    }


def build():
    groups = data()
    samples = [
        f"examples/lantern/catchup-{n}.csv"
        for n in ("baseline", "open", "middle", "current", "watches")
    ]
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.catchupRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-catchup.js").decode()
    html = read("docs/lantern-catchup.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-catchup-data.js", "lantern-catchup.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        k: read(k)
        for k in (
            *samples,
            "tools/lantern_catchup.py",
            "tools/lantern_catchup_local.py",
        )
    }
    example = local.package(
        [files[p] for p in samples[:-1]], "demo", 3, 1800000000, approved=True
    )
    files.update({"sample/" + k: v for k, v in example.items()})
    files["START.ko.md"] = read("pilot/lantern-catchup.ko.md").replace(b"](../", b"](")
    files["docs/lantern-catchup.ko.html"] = web
    files["observations.json"] = (payload + "\n").encode()
    return intro.encode(), web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, content in zip((DATA, HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        if options.check and target.read_bytes() != content:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(content), "bytes")
