"""Rebuild the offline comparison and merchant and agent exercise."""

import argparse
import base64
import hashlib
import json

from tools import lantern_forecast as helper
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_forecast_trial as trial
from .lantern_porch_page import once

NAME = "OfferWatch-Forecast"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")
DATA = ROOT / "docs/lantern-forecast-data.js"


def group(scores):
    return {"rows": list(scores.values()), "total": trial.summary(scores)}


def data():
    first = trial.verify(trial.load())
    second = trial.verify(trial.load(True))
    return {
        "first": group(first),
        "repeat": group({k: s for k, s in second.items() if k in first}),
        "extra": group({k: s for k, s in second.items() if k not in first}),
    }


def build():
    payload = json.dumps(data(), sort_keys=True, separators=(",", ":"))
    intro = "window.forecastRecords = " + payload + ";\n"
    script = intro + read("docs/lantern-forecast.js").decode()
    html = read("docs/lantern-forecast.ko.html").decode()
    if "</script" in script.lower():
        raise ValueError("Unsafe script")
    for path in ("lantern-forecast-data.js", "lantern-forecast.js"):
        html = once(html, f'<script defer src="{path}"></script>', "")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    web = once(html, "</body>", "<script>" + script + "</script>\n</body>").encode()
    files = {
        k: read(k)
        for k in (
            "tools/lantern_forecast.py",
            "tools/lantern_forecast_seller.py",
            "examples/lantern/forecast.py",
            "examples/lantern/forecast.html",
            "examples/lantern/forecast-product.json",
        )
    }
    helper.need(
        files["examples/lantern/forecast.html"].decode().rstrip("\n")
        == helper.block("LEAD-B", "2030-05-12T06:00:00Z", "time", approved=True)
    )
    files["START.ko.md"] = read("pilot/lantern-forecast.ko.md").replace(b"](../", b"](")
    files["docs/lantern-forecast.ko.html"] = web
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
