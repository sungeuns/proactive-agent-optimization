"""Comparable anchor cohorts from the two retail collections. No identifier export."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from . import lantern_latch_pulse_gap_window_overlap_partial as first
from . import lantern_latch_pulse_gap_window_overlap_partial_second as second
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import need

source = second.run.source
data = second.run.data


def unit(year: int) -> bytes:
    """Use the same two inclusion rules, changing only the clock and TSV width."""
    need(type(year) is int and year in (2014, 2015))
    code = second.run.unit()
    if year == 2015:
        return code
    for new, old in (
        (b"16664*24-1; // 2015-08-16 23 UTC", b"16377*24-1; // 2014-11-02 23 UTC"),
        (b"i<16;", b"i<14;"),
        (b"i==15", b"i==13"),
        (b"i<15)", b"i<13)"),
    ):
        need(code.count(new) == 1)
        code = code.replace(new, old)
    return code


def _compile(year, folder):
    exe = Path(folder) / "cohorts"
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


def _decode(raw):
    header, rest = raw.decode("ascii").split("\n", 1)
    need(len(header.split()) == 4 and all(v.isdecimal() for v in header.split()))
    locked, anchor = rest.split("alternative\n")
    return data._parse(locked), data._parse(anchor)


def _earlier():
    need(source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as tmp:
        exe = _compile(2014, tmp)
        with subprocess.Popen(
            ["tar", "--use-compress-program=pigz", "-xOf", source.ZIP, "crawl1.txt"],
            stdout=subprocess.PIPE,
        ) as proc:
            with proc.stdout:
                raw = subprocess.check_output([exe], stdin=proc.stdout)
            need(proc.wait() == 0)
    return _decode(raw)


def load(year: int) -> tuple[dict[str, int], list[list[str]]]:
    """Keep every usable anchor, including rows missing throughout evaluation."""
    need(type(year) is int and year in (2014, 2015))
    # Verify the frozen parser and the prior aggregates before opening an archive.
    reference = second.read()
    if year == 2015:
        diagnostics, locked, anchor = second.run.load()
        exact(diagnostics, reference["coverage"])
        exact(locked[0], reference["locked"]["primary"]["source"])
        exact(anchor[0], reference["anchor_only"]["primary"]["source"])
    else:
        locked, anchor = _earlier()
        exact(locked[0], first.read()["retail"]["source"])
    meta, shops = anchor
    for key in ("rows", "products", "anchors", "valid"):
        exact(meta[key], locked[0][key])
    need(meta["watches"] == meta["registered"] == meta["valid"])
    need(meta["watches"] >= locked[0]["watches"])
    return meta, shops
