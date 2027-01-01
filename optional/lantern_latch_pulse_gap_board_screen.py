"""Recompute file transfers from independent Woo observations and score display frames."""

import json
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_board_screen_run as trial
from . import lantern_latch_pulse_gap_live as live
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import digest, need

run = live.run
FILE = trial.FILE
PIN = "9154cd9bf089d915c6630c1482387db9cd05570fbdea98bd53e79227e7d36682"
ORIGINAL = live.packets


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def packets(row, tables):
    wire = ORIGINAL(row, tables)
    sheets = [run.sheet(*item) for item in tables]
    lines = []
    chain = "0" * 64
    for i in range(1, len(sheets)):
        part = run.g.build(run.SERIES, i, sheets[i - 1 : i + 1])
        lines.append(part)
        doc = run.p.parse(part)["doc"]
        chain = run.p.digest([chain, run.p.digest(doc)])
    merged = lines[0] if len(lines) == 1 else run.g.merge(lines)
    need(merged == wire["full"])
    raw = b"\n".join(lines) + b"\n"
    token = f"{len(tables)}.{len(raw)}.{len(lines)}.{chain}"
    wire["full"] = token.encode("ascii") + b"\n" + raw
    return wire


def grade(doc):
    with (
        patch.object(run, "sources", trial.sources),
        patch.object(live, "packets", packets),
    ):
        result = live.grade(doc)
    for group in ("cases", "arms", "diagnostics"):
        for row in result[group].values() if group == "cases" else [result[group]]:
            row["board"] = row.pop("full")
    return result


if __name__ == "__main__":
    report = grade(read())
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, sort_keys=True))
