"""Export the exact measured Linux agent and a standalone merchant comparison."""

import argparse
import base64
import json

from . import catch_renew_runner as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

EX = "examples/renew-runner/"
APP = lab.ROOT / "artifacts/OfferWatch-Runner.pyz"
KIT = APP.with_suffix(".zip")
UI = lab.ROOT / "docs/renew-runner.ko.html"


def histories():
    lab.verified()
    return [
        r for store in json.loads(lab.OUT.read_bytes())["main"] for r in store["cases"]
    ]


def bundle():
    first = histories()[0]["latest"]
    return _zip(
        {
            APP.name: lab.plan.package(),
            "try.py": source(EX + "try.py"),
            "시작.ko.md": source("pilot/renew-runner.ko.md"),
            "offerwatch_renew_runner_host.py": source(
                "tools/offerwatch_renew_runner_host.py"
            ),
            "offerwatch_renew_show_browser.js": source(
                "tools/offerwatch_renew_show_browser.js"
            ),
            **{k + ".csv": v.encode("ascii") for k, v in first.items()},
        }
    )


def payload():
    rows = lab.verified()
    cases = []
    for case in histories():
        i = case["index"]
        zones = {}
        for j, zone in enumerate(lab.plan.ZONES):
            costs = [x["carts"][j]["cart"] for x in case["steps"]]
            zones[zone] = {
                "csv": case["latest"][zone],
                "carts": [g[3] if g[0] == 201 else None for g in costs],
                "lanes": {
                    r["mode"]: r for r in rows if r["i"] == i and r["zone"] == zone
                },
            }
        cases.append({"name": lab.plan.CASES[i][0], "zones": zones, "restart": i % 3})
    return {"cases": cases, "totals": lab.totals(rows), "sha": lab.sha(bundle())}


def screen():
    html = source(EX + "template.html").decode()
    for mark, replacement in (
        ("RUNNER_DATA", json.dumps(payload(), separators=(",", ":"))),
        ("RUNNER_FILE", base64.b64encode(bundle()).decode()),
        ("RUNNER_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(html.count(mark) == 1 and "</script" not in replacement.lower())
        html = html.replace(mark, replacement)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    if parser.parse_args().write:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(lab.plan.package())
        KIT.write_bytes(bundle())
        UI.write_bytes(screen())
    lab.need(UI.read_bytes() == screen())
    print(KIT.name, len(bundle()), lab.sha(bundle()))
