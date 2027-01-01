"""Perturb the fixed prior schedule with one idle gap after the watched edit."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstreturn_proxy_live as live

ORIGINAL = live.design
PLAN = live.PLAN.with_name("catch-renew-firstreturn-proxy-gap.ko.md")
GAP_US = 500_000


def design():
    for row, times in ORIGINAL():
        if row["cut"] or row["lag"] != 120 or row["rank"] not in (1, 20, 21):
            continue
        yield row, [t if i < row["rank"] else t + GAP_US for i, t in enumerate(times)]


def additions():
    return {
        "additional_plan": live.digest(PLAN.read_bytes()),
        "schedule": live.digest(Path(__file__).read_bytes()),
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("supply the pinned local NGINX binary")
    live.HERE.mkdir(exist_ok=True, parents=True)
    hashes = additions()
    with patch.object(live, "design", design):
        doc = live.measure(Path(sys.argv[1]))
    live.need(additions() == hashes)
    doc["sources"].update(hashes)
    raw = (json.dumps(doc, separators=(",", ":")) + "\n").encode()
    target = live.HERE / (live.digest(raw) + ".json")
    target.write_bytes(raw)
    print(target.relative_to(live.ROOT))
