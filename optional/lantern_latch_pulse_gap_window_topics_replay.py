"""Optional local-archive verification of both CSV implementations over all weeks."""

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_topics_cli as cli
from tools.sale_times import require

from . import lantern_latch_pulse_gap_window_fuel as fuel
from . import lantern_latch_pulse_gap_window_topics as t

band = t.prior.grid.band
ROOT = Path(__file__).resolve().parents[1]
JS = """
const fs=require("node:fs"),checks=require("node:assert/strict");
const cli=require("./tools/lantern_latch_pulse_gap_window_topics.js");
const rows=JSON.parse(fs.readFileSync(0,"utf8"));
for(const [catalog,requests,expected] of rows){
 checks.deepEqual(cli.costs(catalog,requests),expected);
}
console.log(rows.length);
"""


def files(group, w):
    data = [cli.CAT]
    requests = [cli.CHANGES]
    for i, (ts, values) in enumerate(group):
        name = f"P{i:03}"
        data.append(f"{name},{values[0] - 22},{values[0] - 18}")
        path = band.rhythm.poll.years.events.week(
            ts, values, band.base.START + w * band.core.WEEK
        )
        requests.extend(
            f"{name},{j},{at * 1000},{value},1" for j, (at, value) in enumerate(path, 1)
        )
    return ("\n".join(data) + "\n").encode(), ("\n".join(requests) + "\n").encode()


def verify(source, year):
    raw = source.read()["panels"][year]
    samples = []

    def collect(group, w):
        c, r = files(group, w)
        items = cli.catalog(c)
        changes = cli.parse_edits(r, items)
        expected = cli.costs(items, changes)
        samples.append([c.decode(), r.decode(), expected])
        return [(stamp // 1000, i, b, a) for stamp, i, b, a in changes]

    with patch.object(band, "events", collect):
        result = source.panel(year)
    require((result if source is t else result[1]) == raw)
    proc = subprocess.run(
        ["node", "-e", JS],
        cwd=ROOT,
        input=json.dumps(samples).encode(),
        stdout=subprocess.PIPE,
        check=True,
    )
    require(int(proc.stdout) == len(samples) == raw["weeks"])
    require(sum(x[2]["items"] for x in samples) == raw["item_weeks"])
    require(sum(x[2]["publications"] for x in samples) == raw["publications"])
    for level, d in raw["widths"].items():
        for key in ("deliveries", "filtered"):
            require(sum(x[2]["widths"][level][key] for x in samples) == d[key])
    return len(samples)


if __name__ == "__main__":
    total = 0
    for source in (t, fuel):
        for year in sorted(t.YEARS):
            count = verify(source, year)
            total += count
            print(source.STEM, year, count, flush=True)
    print("Two implementations checked against archive weeks:", total)
