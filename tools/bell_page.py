"""Author the offline, self-contained Bell trial from checked screen and replay evidence."""

import argparse
import base64
import json

from optional import (
    ack_backoff,
    ack_check,
    ack_history,
    ack_live,
    bell_check,
    bell_history,
    bell_live,
    bell_offset,
    bell_recover,
)
from tools import ack_kit, bell_kit
from tools.sale_times import require

ROOT = bell_kit.ROOT
DEST = ROOT / "docs/bell.ko.html"


def live(long):
    data = json.loads(bell_live.path(long).read_bytes())
    check = bell_check.verify(data, long)
    for a, row in check["agents"].items():
        row["checks"] = [
            entry["reply"]["traffic"][-3][0] - data["origin"]
            for entry in data["lanes"][a]["ticks"]
            if entry["reply"]["state"] == "checked"
        ]
        require(len(row["checks"]) == row["carts"])
    check["periods"] = [
        [
            data["changes"][k]["confirmed"] - data["origin"],
            data["changes"][k + 1]["began"] - data["origin"],
        ]
        for k in (2, 4)
    ]
    return check


def history():
    data = json.loads(bell_history.OUT.read_bytes())
    bell_history.verify(data)
    out = {}
    for name, group in data["panels"].items():
        options = next(iter(group["evaluation"].values()))["faults"]
        out[name] = {}
        for option in options:
            counts, rows, _ = bell_history.aggregate(group, option)
            out[name][option] = {
                "n": counts["watches"],
                "both": counts["both"],
                "incoming": counts["delivered"],
                "hours": group["training"]["hours"],
                "methods": {
                    k: [rows[k][f] for f in ("both", "carts", "reads")]
                    for k in (
                        "weekly",
                        "fixed",
                        "material",
                        "total",
                        "refresh",
                        "adaptive",
                    )
                },
            }
    return out


def render():
    recovery = json.loads(bell_recover.OUT.read_bytes())
    bell_recover.verify(recovery)
    offsets = bell_offset.run()
    require(offsets == json.loads(bell_offset.OUT.read_bytes()))
    cost = json.loads(ack_history.OUT.read_bytes())
    ack_history.verify(cost)
    candidates = json.loads(ack_backoff.OUT.read_bytes())
    ack_backoff.verify(candidates)
    material = {
        "schedules": {
            scenario: {
                method: [row["messages"], row["both"], row["reply"]]
                for method, row in rows.items()
            }
            for scenario, rows in candidates["scenarios"].items()
        },
        "receipts": [
            ack_check.verify(json.loads(ack_live.path(long).read_bytes()), long)[
                "agents"
            ]
            for long in (False, True)
        ],
        "cost": {
            scenario: {
                method: [row["messages"], row["both"], row["reply"]]
                for method, row in rows.items()
            }
            for scenario, rows in cost["scenarios"].items()
        },
        "stores": [live(i) for i in range(4)],
        "history": history(),
        "recovery": recovery["scenarios"],
        "offsets": offsets["rows"],
    }
    for kit in (ack_kit, bell_kit, bell_live.counter_kit):
        material[kit.ZIP.name] = base64.b64encode(kit.package()).decode()
    document = (ROOT / "tools/bell.html").read_text()
    for k, payload in (
        ("DATA", json.dumps(material, separators=(",", ":")).replace("<", "\\u003c")),
        ("APP", (ROOT / "tools/bell_ui.js").read_text()),
    ):
        mark = "/* " + k + " */"
        require(document.count(mark) == 1 and "</script" not in payload.lower())
        document = document.replace(mark, payload)
    return document.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    check = cli.parse_args().check
    page = render()
    if check:
        require(DEST.read_bytes() == page)
    else:
        DEST.write_bytes(page)
    print(DEST)
