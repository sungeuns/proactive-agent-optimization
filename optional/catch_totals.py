"""Recover comparable delivered cents on the frozen two-period watch panels.

Only the anonymous rows are returned to the in-memory simulation. The source
archive, seller identifiers, anchor prices and hourly totals are not exported.
"""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from . import lantern_latch_pulse_gap_window_overlap_run as previous
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import digest, need

data = previous.trial.data
source = data.source
HOURS = data.data.HOURS
MEMBERS = {2014: "crawl1.txt", 2015: "crawl2.txt"}


def unit(year: int) -> bytes:
    """Extend the anonymous output only, leaving the original H/L/- mask intact."""
    code = data.unit(year)
    marker = b"groups[it->second].push_back(week);"
    need(code.count(marker) == 1)
    return code.replace(
        marker,
        b"""if(relaxed) {
                week += ":" + to_string(r.total());
                for(int t=TRAIN+1;t<=STOP;++t)
                    week += "," + to_string(sameFee[t] ? p[t] : 0);
            }
            groups[it->second].push_back(week);""",
    )


def sources():
    prior = previous.read()["sources"]
    return {
        "parent": previous.PIN,
        "archive": source.SHA,
        "source": source.SOURCE,
        "credit": prior["credit"],
        "members": {str(y): name for y, name in MEMBERS.items()},
        "units": {str(y): digest(unit(y)) for y in MEMBERS},
        "importer": digest(Path(__file__).read_bytes()),
    }


def _row(token):
    labels, payload = token.split(":")
    need(payload.replace(",", "").isdecimal())
    anchor, *totals = map(int, payload.split(","))
    need(anchor > 0 and len(totals) == HOURS)
    cap = anchor * 95 // 100
    need(labels == "".join("-" if not v else "H" if v > cap else "L" for v in totals))
    return labels, (cap, totals)


def _decode(raw):
    """Check every hour and reuse the frozen cohort and aggregation checks."""
    prefix, anchor = raw.decode("ascii").split("alternative\n")
    header, *groups = anchor.splitlines()
    rows = [header]
    shops = []
    for group in groups:
        labels, values = [], []
        for token in group.split():
            mask, amounts = _row(token)
            labels.append(mask)
            values.append(amounts)
        rows.append(" ".join(labels))
        shops.append(values)
    original = prefix + "alternative\n" + "\n".join(rows) + "\n"
    locked, (meta, _) = data._decode(original.encode("ascii"))
    return locked[0], meta, shops


def _compile(year, folder):
    exe = Path(folder) / "totals"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-x",
            "c++",
            "-",
            "-o",
            exe,
        ],
        input=unit(year),
        check=True,
    )
    return exe


def load(year: int) -> tuple[dict[str, int], list[list[tuple[int, list[int]]]]]:
    """Return metadata and merchant groups of (95% cap, 168 totals), 0 if missing."""
    need(type(year) is int and year in MEMBERS)
    reference = previous.read()["panels"][str(year)]["meta"]
    need(source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as folder:
        exe = _compile(year, folder)
        with subprocess.Popen(
            ["tar", "--use-compress-program=pigz", "-xOf", source.ZIP, MEMBERS[year]],
            stdout=subprocess.PIPE,
        ) as proc:
            with proc.stdout:
                raw = subprocess.check_output([exe], stdin=proc.stdout)
            need(proc.wait() == 0)
    locked, meta, shops = _decode(raw)
    if year == 2014:
        exact(locked, data.first.read()["retail"]["source"])
    else:
        prior = data.second.read()
        diagnostics = list(map(int, raw.split(b"\n", 1)[0].split()))
        exact(
            diagnostics,
            [
                prior["coverage"][key]
                for key in ("maximum", "sufficient", "at_end", "blank_hours")
            ],
        )
        exact(locked, prior["locked"]["primary"]["source"])
    exact(meta, reference)
    return meta, shops
