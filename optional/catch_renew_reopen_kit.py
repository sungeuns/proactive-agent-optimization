"""Build the Korean offline lab from the verified cart and timer records."""

import argparse
import base64
import json

from tools import offerwatch_renew_reopen as agent

from . import catch_renew_reopen as store
from . import catch_renew_reopen_plus as plus
from . import catch_renew_reopen_watch as watch
from . import catch_renew_sentry_app as seller
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

APP = plus.build.APP
KIT = APP.with_name("OfferWatch-Reopen.zip")
ROOT, need = store.ROOT, store.need
UI = ROOT / "docs/renew-reopen.ko.html"
EX = "examples/renew-reopen/"


def sample():
    case = json.loads(store.OUT.read_bytes())["main"][0]["cases"][1]
    need(case["scene"] == "late")
    rows = [v[1] for v in case["steps"]]
    rows[2][-1] = case["cut"]
    rows[3][-1] = case["cut"] + 5000
    return agent.r.csv(["PocketLab", "CL-101", "63122"], rows)


def bundle():
    store.verified()
    plus.verified()
    return _zip(
        {
            APP.name: plus.build.package(),
            seller.APP.name: seller.package(),
            "offerwatch_renew_reopen_watch.py": source(
                "tools/offerwatch_renew_reopen_watch.py"
            ),
            "try.py": source(EX + "try.py"),
            "recheck.py": source(EX + "recheck.py"),
            "wait_for_offer.py": source(EX + "wait_for_offer.py"),
            "wait_changed.py": source(EX + "wait_changed.py"),
            "63122.csv": sample().encode(),
            "시작.ko.md": source("pilot/renew-reopen.ko.md"),
            "renew-sentry-mcp.ko.md": source("pilot/renew-sentry-mcp.ko.md"),
        }
    )


def screen():
    scores = watch.verified()
    clock = []
    for rep, trial in enumerate(json.loads(watch.OUT.read_bytes())["main"]):
        for c in trial["cases"]:
            t = c["cut"]
            rows = []
            for x in c["lanes"]:
                y = next(
                    z
                    for z in scores
                    if z["scene"] == c["scene"]
                    and z["mode"] == x["mode"]
                    and z["rep"] == rep
                )
                pts = [
                    n - t for name, ts in x["frames"] if name == "expected" for n in ts
                ]
                rows.append(
                    {
                        "mode": x["mode"],
                        "reads": [q[0] - t for q in x["reads"]],
                        "first": pts[0] if pts else None,
                        "last": pts[-1] if pts else None,
                        "hit": y["hit"],
                        "expected": y["expected"],
                    }
                )
            eligible = rows[0]["expected"]
            clock.append(
                {
                    "rep": rep,
                    "scene": c["scene"],
                    "begin": max(0, c["at"] - t) if eligible else None,
                    "until": c["new"][-1] - t if eligible else None,
                    "rows": rows,
                }
            )
    kit = bundle()
    data = {
        "clock": clock,
        "totals": watch.totals(scores),
        "store": store.totals(store.verified()),
        "csv": sample(),
        "sha": store.sha(kit),
    }
    html = source(EX + "template.html").decode()
    for name, value in (
        ("REOPEN_DATA", json.dumps(data, separators=(",", ":"))),
        ("REOPEN_ZIP", base64.b64encode(kit).decode()),
        ("REOPEN_SCRIPT;", source(EX + "ui.js").decode()),
    ):
        need(html.count(name) == 1 and "</script" not in value.lower())
        html = html.replace(name, value)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    if parser.parse_args().write:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(plus.build.package())
        store.build.APP.write_bytes(store.build.package())
        KIT.write_bytes(bundle())
        UI.write_bytes(screen())
    need(UI.read_bytes() == screen())
    print(KIT.name, len(bundle()), store.sha(bundle()))
