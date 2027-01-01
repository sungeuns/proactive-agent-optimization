"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read
from tools.lantern_chime_seller import SAMPLE, SAMPLE_TIME, export, utc

from . import lantern_chime_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Chime"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-chime-data.js"


def data():
    result = []
    for again in (False, True):
        doc = trial.load(again)
        scores = trial.verify(doc)
        index = {c["case"]: c for c in doc["cases"]}
        for group in (
            (trial.PULL, trial.GUARDS)
            if again
            else (trial.MAIN, trial.FAULTS, trial.GUARDS)
        ):
            rows = []
            for name in group:
                c = index[name]
                zero = c["epoch"]
                for k, r in scores[name].items():
                    if r["ok"]:
                        r["first"] -= zero
                        r["cleared"] -= zero
                    arrivals = [] if k == "plain" else c.get("arrivals", [])
                    r["received"] = [rev for _, _, rev in arrivals]
                    r["meta"] = sum(
                        len(
                            c["edits"][rev - 1][2][
                                "html" if k in ("early", "korean") else "ical"
                            ].encode()
                        )
                        for _, _, rev in arrivals
                    )
                    r["http"] = sum(
                        sum(o[f] for f in ("request", "headers", "bytes"))
                        for key, target, _, _, o, _ in c.get("wire", [])
                        if key == k and target
                    )
                rows.append(
                    {
                        "case": name,
                        "sequence": [c["initial"][1]["jobs"][0] * 1000 - zero]
                        + [
                            h[1]["check"] * 1000 - zero if h[1]["check"] else None
                            for _, h, _ in c["edits"]
                        ],
                        "scores": scores[name],
                    }
                )
            result.append(rows)
    return result


def build():
    groups = data()
    sample = SAMPLE.read_bytes()
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = (
        "window.chimeRecords = "
        + payload
        + ";\nwindow.chimeSample = "
        + json.dumps(sample.decode())
        + ";\n"
    )
    script = intro + read("docs/lantern-chime.js").decode()
    html = read("docs/lantern-chime.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-chime-data.js", "lantern-chime.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        k: read(k)
        for k in (
            "tools/lantern_forecast.py",
            "tools/lantern_chime_seller.py",
            "examples/lantern/chime-seller.csv",
            "tools/lantern_chime.py",
            "tools/lantern_chime_inbox.py",
            "examples/lantern/chime.py",
        )
    }
    files["notice.ics"] = export(sample, now=utc(SAMPLE_TIME))
    files["notice.html"] = export(sample, now=utc(SAMPLE_TIME), fmt="html")
    files["START.ko.md"] = read("pilot/lantern-chime.ko.md").replace(b"](../", b"](")
    files["docs/lantern-chime.ko.html"] = web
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
