"""Exploratory HTTP/2 study after seeing the main results."""

import subprocess
import sys
from unittest.mock import patch

from . import catch_renew_dropwave_live as live

MODES = ("keep1000", "attach", "wave")
JS = live.JS.with_name("catch_renew_dropwave_stream.cjs")
LIB = live.LIB.with_name("offerwatch_renew_dropwave_stream.cjs")
PLAN = live.PLAN.with_name("catch-renew-dropwave-stream-plan.ko.md")


def sources():
    return live.sources() | {
        str(p.relative_to(live.ROOT)): live.sha256(p.read_bytes()).hexdigest()
        for p in (
            JS,
            LIB,
            PLAN,
            live.ROOT / "optional/catch_renew_dropwave_stream_live.py",
        )
    }


def schedule(n):
    with patch.object(live, "MODES", MODES):
        return live.schedule(n)


def session(n, plan, merchant):
    with patch.object(live, "JS", JS):
        return live.session(n, plan, merchant)


def capture():
    live.HERE.mkdir(exist_ok=True, parents=True)
    data = {
        "sources": sources(),
        "runs": [],
        "boot": [],
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
    }
    for shop in (1, 2):
        before = live.stamp()
        with live.warm.shop() as lab:
            ready = live.stamp()
            initial = lab.edit(120000)
            data["boot"].append({"before": before, "ready": ready, "initial": initial})
            data["runs"].extend(session(shop, schedule(shop), lab))
        if data["sources"] != sources():
            raise ValueError("Source change")
        live.keep(data)
    return data


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    capture()
