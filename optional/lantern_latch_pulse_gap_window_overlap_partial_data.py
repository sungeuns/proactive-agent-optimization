"""Local weekly panels. Return only public counts and anonymous H/L/- rows."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require

from . import lantern_latch_pulse_gap_retail as previous
from . import patrol_hour as source
from . import station_history as station

REDUCER = Path(__file__).with_suffix(".cpp")
HOURS = 168
RETAIL_FIELDS = [
    "rows",
    "products",
    "anchors",
    "valid",
    "registered",
    "sellers",
    "train_pairs",
    "previous_missing",
    "previous_pairs",
    "previous_episodes",
    "fee_mismatch",
]


def _counts(shops):
    """Count transitions only within each 168-hour row. A gap breaks adjacency."""
    watches = missing = returns = pairs = episodes = 0
    for shop in shops:
        require(shop)
        for row in shop:
            require(len(row) == HOURS and set(row) <= set("HL-"))
            watches += 1
            gaps = row.count("-")
            resumed = row.count("-H") + row.count("-L")
            missing += gaps
            returns += resumed
            # Each known hour has a known predecessor except starts and returns.
            pairs += HOURS - gaps - (row[0] != "-") - resumed
            episodes += row.count("HL")
    return {
        "shops": len(shops),
        "watches": watches,
        "hours": HOURS * watches,
        "missing": missing,
        "returns": returns,
        "pairs": pairs,
        "episodes": episodes,
    }


def _diesel_row(week):
    states = []
    for hour in range(HOURS):
        price = week.current(hour * 3600)
        states.append("-" if price is None else "H" if price > week.ceiling else "L")
    return "".join(states)


def diesel() -> tuple[dict[str, int], list[list[str]]]:
    """One group per local wall-clock week, in XML station order within weeks."""
    path = station.ARCHIVE
    require(path.stat().st_size == 31747153 and source.digest(path) == station.DIGEST)
    starts = [block + k * station.WEEK for block in station.BLOCKS for k in range(4)]
    shops = [[] for _ in starts]
    ids = set()
    automatic = with_diesel = updates = eligible = 0
    with ZipFile(path) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, entry in ElementTree.iterparse(raw):
            if entry.tag != "pdv":
                continue
            key = entry.attrib["id"]
            require(key not in ids)
            ids.add(key)
            if entry.find('./horaires[@automate-24-24="1"]') is not None:
                automatic += 1
                data = station.trace(entry)
                if data:
                    with_diesel += 1
                    updates += len(data[0])
                    used = False
                    for start, shop in zip(starts, shops, strict=True):
                        week = station.window(data, start)
                        if week is not None:
                            shop.append(_diesel_row(week))
                            used = True
                    eligible += used
            entry.clear()
    counts = _counts(shops)
    return counts | {
        "stations": len(ids),
        "automatic": automatic,
        "diesel": with_diesel,
        "distinct_updates": updates,
        "eligible_stations": eligible,
        "station_weeks": counts["watches"],
    }, shops


def compile_reducer(folder):
    """Use the earlier first-observation, duplicate and conflict rules unchanged."""
    require(source.digest(source.REDUCER) == previous.BASE_SHA)
    binary = Path(folder) / "partial"
    base = source.REDUCER.read_text().split("int main(", 1)[0]
    subprocess.run(
        [
            "g++",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-std=c++17",
            "-x",
            "c++",
            "-",
            "-o",
            binary,
        ],
        input=(base + REDUCER.read_text()).encode(),
        check=True,
    )
    return binary


def _parse(text):
    header, *groups = text.splitlines()
    meta = dict(zip(RETAIL_FIELDS, map(int, header.split()), strict=True))
    shops = [line.split() for line in groups]
    counts = _counts(shops)
    require(counts["shops"] == meta["sellers"])
    require(counts["watches"] == meta["registered"])
    require(counts["missing"] == meta["previous_missing"] + meta["fee_mismatch"])
    require(counts["pairs"] <= meta["previous_pairs"])
    require(counts["episodes"] <= meta["previous_episodes"])
    return counts | meta, shops


def retail() -> tuple[dict[str, int], list[list[str]]]:
    """December 1–7, 2014 UTC. Group by merchant and mask anchor fee changes."""
    require(source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as tmp:
        binary = compile_reducer(tmp)
        with subprocess.Popen(
            ["tar", "--use-compress-program=pigz", "-xOf", source.ZIP, "crawl1.txt"],
            stdout=subprocess.PIPE,
        ) as data:
            with data.stdout:
                out = subprocess.run(
                    [binary], stdin=data.stdout, stdout=subprocess.PIPE, check=True
                )
            require(data.wait() == 0)
    return _parse(out.stdout.decode("ascii"))
