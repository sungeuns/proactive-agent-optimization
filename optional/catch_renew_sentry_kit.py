"""Bundle an offline receipt comparison and the exact MCP pilot used for timing."""

import argparse
import base64
import json

from . import catch_renew_sentry as lab
from . import catch_renew_sentry_app as app
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

APP = app.APP
KIT = APP.with_suffix(".zip")
UI = lab.ROOT / "docs/renew-sentry.ko.html"
EX = "examples/renew-sentry/"


def bundle():
    lab.verified()
    case = json.loads(lab.OUT.read_bytes())["main"][0]["cases"][1]
    files = {
        APP.name: app.package(),
        "host.py": source(EX + "host.py"),
        "시작.ko.md": source("pilot/renew-sentry.ko.md"),
        "renew-sentry-mcp.ko.md": source("pilot/renew-sentry-mcp.ko.md"),
        "renew-runner.ko.md": source("pilot/renew-runner.ko.md"),
    }
    for zone, csv in case["latest"].items():
        key, rows = lab.lab.agent.w.parse(csv)
        files[zone + ".csv"] = lab.lab.agent.csv(key, rows[-4:]).encode()
    return _zip(files)


def screen():
    rows = lab.verified()
    data = json.loads(lab.OUT.read_bytes())
    cases = {c["scene"]: c for d in data["main"] for c in d["cases"]}
    for row in rows:
        c = cases[row["scene"]]
        x = next(
            l
            for l in c["lanes"]
            if l["mode"] == row["mode"] and l["zone"] == row["zone"]
        )
        row["samples"] = [
            [label, [t - c["open"] for t in times]] for label, times in x["frames"]
        ]
    kit = bundle()
    payload = {"rows": rows, "totals": lab.totals(rows), "sha": lab.sha(kit)}
    html = source(EX + "template.html").decode()
    for tag, value in (
        ("SENTRY_DATA", json.dumps(payload, separators=(",", ":"))),
        ("SENTRY_BUNDLE", base64.b64encode(kit).decode()),
        ("SENTRY_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(html.count(tag) == 1 and "</script" not in value.lower())
        html = html.replace(tag, value)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    if parser.parse_args().write:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(app.package())
        KIT.write_bytes(bundle())
        UI.write_bytes(screen())
    lab.need(UI.read_bytes() == screen())
    print(KIT.name, len(bundle()), lab.sha(bundle()))
