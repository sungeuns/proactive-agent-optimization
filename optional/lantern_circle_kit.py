"""Recompute matched opportunities and build a no-network workbook and starter kit."""

import argparse
import base64
import hashlib
import json

from tools import lantern_circle_audit as audit
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_circle as study
from .lantern_porch_page import once

NAME = "OfferWatch-Circle"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-circle-data.js"


def paired(doc, old, new):
    """One local grant per trial. Only verified closed-world fixture outputs."""
    lines = [",".join(audit.HEADER)]
    for i, row in enumerate(doc["rows"]):
        eligible = row["kind"] not in ("none", "revoke")
        t = row["start"]
        start = next(
            (
                z["edit"]["finish"] - t
                for z in row["rounds"][1:]
                if z["edit"]["limit"] == 0 and len(z["edit"]["members"]) == 20
            ),
            0,
        )
        displays = {}
        for key in (old, new):
            found = displays[key] = {}
            for step in row["rounds"][1:]:
                arm = step["arms"][key]
                for slot, status, *_ in arm["calls"]:
                    if status == "ready":
                        assert slot not in found and step["lanes"][key]["ms"] >= 500
                        found[slot] = [
                            1,
                            1,
                            step["lanes"][key]["first"] - t,
                            arm["candidate"]["krw"],
                            1,
                        ]
        for j in range(100):
            allowed = eligible and j == (37 * i + 19) % 100
            fields = [
                f"w{100 * i + j + 1:08}",
                int(allowed),
                start if allowed else 0,
                row["drop"]["start"] - t,
                297700 if allowed else "",
            ]
            for key in (old, new):
                fields.extend(displays[key].get(f"w{j:02}", [1, 0, "", "", ""]))
            lines.append(",".join(map(str, fields)))
    return ("\n".join(lines) + "\n").encode()


def data():
    doc = study.load()
    scores = study.check(doc)
    totals = study.summary(scores)
    for fmt in ("json", "html"):
        for old in study.POLICIES:
            for new in study.POLICIES:
                a, b = fmt + "_" + old, fmt + "_" + new
                results = audit.audit(paired(doc, a, b))
                study.exact(
                    [
                        results["paired_eligible"],
                        results["controls"],
                        results["old_valid"],
                        results["new_valid"],
                    ],
                    [6, 794, totals[a]["shown"], totals[b]["shown"]],
                )
                study.exact(
                    results["paired"]["lost"],
                    sum(r[a]["shown"] > r[b]["shown"] for r in scores.values()),
                )
    csv = paired(doc, "json_all", "json_local")
    sample = read("examples/lantern/circle-audit.csv")
    return {
        "scores": scores,
        "totals": totals,
        "sample": sample.decode(),
        "audit": audit.audit(sample),
        "measured": audit.audit(csv),
    }, csv


def build():
    obj, csv = data()
    values = json.dumps(obj, separators=(",", ":"), sort_keys=True)
    intro = "window.circleRecords = " + values + ";\n"
    script = intro + read("docs/lantern-circle.js").decode()
    html = read("docs/lantern-circle.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-circle-data.js", "lantern-circle.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        p: read(p)
        for p in (
            "tools/lantern_circle.py",
            "tools/lantern_circle_audit.py",
            "examples/lantern/circle.py",
            "examples/lantern/circle.ndjson",
            "examples/lantern/circle-audit.csv",
            "pilot/lantern-circle-audit.ko.md",
        )
    }
    files["START.ko.md"] = read("pilot/lantern-circle.ko.md").replace(b"](../", b"](")
    files["docs/lantern-circle.ko.html"] = web
    files["observations.json"] = (values + "\n").encode()
    files["matched.csv"] = csv
    return intro.encode(), web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, payload in zip((DATA, HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        if options.check and target.read_bytes() != payload:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(payload), "bytes")
