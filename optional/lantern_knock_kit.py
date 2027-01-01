"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read
from tools.lantern_circle_audit import HEADER, audit

from . import lantern_knock_trial as trial
from .lantern_knock_run import MODES
from .lantern_porch_page import once

NAME = "OfferWatch-Knock"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-knock-data.js"
PAIR = ROOT / "examples/lantern/knock-pair.csv"


def paired(groups):
    """Additional study, dual subscription versus intermediate check and start."""
    lines = [",".join(HEADER)]
    for i, c in enumerate(groups[3] + groups[4], 1):
        ok = c["case"] not in trial.GUARDS
        start = c["to"] or c["from"]
        fields = [f"w{i:08d}", int(ok), start, start + 3000, 100000 if ok else ""]
        for key in ("korean", "early"):
            row = c["scores"][key]
            if row["ok"]:
                fields.extend([1, 1, row["first"], 100000, 1])
            else:
                trial.need("first" not in row and row["state"] != "short")
                fields.extend([1, 0, "", "", ""])
        lines.append(",".join(map(str, fields)))
    sample = ("\n".join(lines) + "\n").encode()
    trial.exact(
        audit(sample)["paired"], {"both": 5, "lost": 1, "gained": 2, "neither": 0}
    )
    return sample


def data():
    result = []
    for again in (False, True):
        raw = trial.load(again)
        scores = trial.verify(raw)
        cases = {e["case"]: e for e in raw["cases"]}
        for name in scores:
            e = cases[name]
            for k in MODES:
                row = scores[name][k]
                row["signals"] = [
                    at - e["epoch"]
                    for _, at, topic, _ in e["arrivals"]
                    if k in trial.recipients(again, name, topic)
                ]
                if row["ok"]:
                    row["first"] -= e["epoch"]
                    row["cleared"] -= e["epoch"]
        for group in (
            (trial.OUTAGES, trial.GUARDS)
            if again
            else (trial.MAIN, trial.FAULTS, trial.GUARDS)
        ):
            rows = []
            for key in group:
                c = cases[key]
                zero = c["epoch"]
                rows.append(
                    {
                        "case": key,
                        "from": c["initial"][1]["jobs"][0] * 1000 - zero,
                        "to": c["start"][1]["due"] * 1000 - zero
                        if "start" in c
                        else None,
                        "scores": scores[key],
                    }
                )
            result.append(rows)
    return result


def build():
    groups = data()
    pair = paired(groups)
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.knockRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-knock.js").decode()
    html = read("docs/lantern-knock.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-knock-data.js", "lantern-knock.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        k: read(k)
        for k in (
            "tools/lantern_forecast.py",
            "tools/lantern_circle_audit.py",
            "tools/lantern_knock.py",
            "tools/lantern_knock_store.py",
            "examples/lantern/knock.py",
        )
    }
    files["examples/lantern/knock-pair.csv"] = pair
    files["START.ko.md"] = read("pilot/lantern-knock.ko.md").replace(b"](../", b"](")
    files["docs/lantern-knock.ko.html"] = web
    files["observations.json"] = (payload + "\n").encode()
    return intro.encode(), pair, web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, content in zip((DATA, PAIR, HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        if options.check and target.read_bytes() != content:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(content), "bytes")
