"""Offline storage benchmark on simultaneous French fuel quotes, without gap filling."""

import hashlib
import json
from collections import Counter, defaultdict
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require

from . import station_history as source

FUELS = {"1": "Gazole", "5": "E10", "6": "SP98"}
LENGTH = 150
CREDIT = {
    "author": "French Ministry of Economy, Prix Carburants",
    "source": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
    "archive": "2025, file dated 2026-01-05",
    "sha256": source.DIGEST,
    "license": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
    "changes": (
        "Excluded stations with recorded outages or closures. Selected the first "
        "150 simultaneous positive Gazole, E10 and SP98 quotes per eligible station "
        "in integer euro cents per ten litres. Storage history experiment only."
    ),
}


def _block(prices, counts):
    # Use recorded local wall labels only for ordering and matching. These
    # observations cannot establish continuous stock or a discount deadline.
    quotes = defaultdict(dict)
    for quote in prices:
        key = quote.get("id")
        if key not in FUELS:
            continue
        require(quote.get("nom") == FUELS[key])
        when = source.instant(quote.attrib["maj"])
        require(0 <= when < 365 * source.DAY)
        price = source.amount(quote.attrib["valeur"])
        row = quotes[when]
        # Even identical duplicates make the recorded triplet ineligible.
        row[key] = price if key not in row and price > 0 else None
    rows = [[], [], []]
    for when in sorted(quotes):
        row = quotes[when]
        if len(row) != len(FUELS):
            counts["incomplete_ticks"] += 1
        elif not all(row.values()):
            counts["invalid_ticks"] += 1
        else:
            counts["synchronized_ticks"] += 1
            if len(rows[0]) < LENGTH:
                for dest, key in zip(rows, FUELS, strict=True):
                    dest.append(row[key])
    return rows if len(rows[0]) == LENGTH else None


def _read(stream):
    counts = Counter(
        stations=0,
        source_prices=0,
        empty_prices=0,
        interrupted=0,
        incomplete_ticks=0,
        invalid_ticks=0,
        synchronized_ticks=0,
        too_short=0,
    )
    ids, groups = set(), []
    for _, station in ElementTree.iterparse(stream):
        if station.tag != "pdv":
            continue
        key = station.attrib["id"]
        require(key and key not in ids)
        ids.add(key)
        counts["stations"] += 1
        prices = station.findall("prix")
        empty = sum(not p.attrib for p in prices)
        counts["source_prices"] += len(prices) - empty
        counts["empty_prices"] += empty
        # The source also uses empty XML placeholders with no incident data.
        events = station.findall("rupture") + station.findall("fermeture")
        if any(e.attrib or len(e) or (e.text or "").strip() for e in events):
            counts["interrupted"] += 1
        else:
            block = _block(prices, counts)
            if block is None:
                counts["too_short"] += 1
            else:
                groups.append(block)
        station.clear()
    counts["groups"] = len(groups)
    require(
        counts["stations"] == counts["interrupted"] + counts["too_short"] + len(groups)
    )
    return dict(counts), groups


def panels():
    """Return station counts and anonymous, chronological 3 × 150 blocks."""
    with source.ARCHIVE.open("rb") as data:
        require(hashlib.file_digest(data, "sha256").hexdigest() == source.DIGEST)
        data.seek(0)
        with (
            ZipFile(data) as archive,
            archive.open("PrixCarburants_annuel_2025.xml") as stream,
        ):
            return _read(stream)


if __name__ == "__main__":
    print(json.dumps(panels()[0], sort_keys=True))
