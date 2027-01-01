"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_peak_release as plugin
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_peak_pair as pair
from . import lantern_peak_panel as panel
from . import lantern_peak_trial as trial
from . import lantern_peak_wake as wake
from .lantern_porch_page import once

NAME = "OfferWatch-Peak"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-peak-data.js"


def data(report):
    comparison = pair.verify()
    signals = wake.verify()
    return {
        "drops": trial.verify(trial.load(declines=True), declines=True),
        "strong": comparison["trial"]["proven"],
        "wake": [
            {
                "motion": signals["samples"][k]["motion"],
                "loss": signals["sum_of_four_phases"][k],
                "pair": comparison["results"][k]["5"],
            }
            for k in ("1", "2")
        ],
        "trace": trial.verify(trial.load(again=True), again=True),
        "keys": trial.MODES,
        "panel": [report["results"][k]["21"]["schedules"] for k in ("1", "2")],
    }


def samples():
    groups = {}
    rows = trial.load(again=True)["case"]["reads"]
    # Witness application after a genuine process restart. Renumber just the
    # selected visits in this independent, shortened product exercise.
    for i, kind in enumerate(("start", "first", "same", "return"), 1):
        r = rows[(0, 1, 2, 6)[i - 1]]
        for mode in ("plain", "current", "two", "peaks"):
            groups[f"sample/{mode}/{kind}.html"] = r["pages"][mode][1]["html"].encode()
        if i in (2, 4):
            cart = r["attempts"]["peaks"]["cart"][1]["after"]
            groups["sample/" + kind + ".json"] = trial.canonical(
                {"shop": "demo", "seq": i, "cart": cart}
            )
    # The control that checks every in-budget state collected a separate
    # current cart on all 45 downward visits. The final audit is not a drop.
    rows = trial.load(declines=True)["case"]["reads"]
    for i, row in enumerate(rows[:-1]):
        stem = f"sample/decreases/{i:02}"
        groups[stem + ".html"] = row["pages"]["two"][1]["html"].encode()
        if i:
            cart = row["attempts"]["every"]["cart"][1]["after"]
            groups[stem + ".json"] = trial.canonical(
                {"shop": "demo", "seq": i + 1, "cart": cart}
            )
    return groups


def build():
    report = panel.verify()
    groups = data(report)
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":"))
    intro = "window.peakRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-peak.js").decode()
    html = read("docs/lantern-peak.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-peak-data.js", "lantern-peak.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = samples()
    for name in (
        "lantern_tag_local",
        "lantern_bell",
        "lantern_peak",
        "lantern_peak_local",
        "lantern_peak_demo",
    ):
        path = "tools/" + name + ".py"
        files[path] = read(path)
    files[plugin.ZIP.name] = plugin.package()
    files["CREDIT.txt"] = (json.dumps(report["credit"], indent=2) + "\n").encode()
    files["START.ko.md"] = read("pilot/lantern-peak.ko.md").replace(b"](../", b"](")
    files["docs/lantern-peak.ko.html"] = web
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
