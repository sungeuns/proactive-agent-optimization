"""Same four desktops and catalog changes. Replace only the fourth control."""

import sys
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_board as board
from tools import lantern_latch_cancel as device

from . import lantern_latch_close as compare
from .lantern_latch_close import ROOT, base, need, route, sprint

original_sources = compare.sources
old_setup = compare.setup


def sources():
    return original_sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "tools/lantern_latch_board.py",
            "tools/lantern_latch_cancel.py",
            "optional/lantern_latch_map.py",
            "optional/lantern_latch_map.php",
            "research/lantern-latch-map-plan.ko.md",
        )
    }


def setup(site):
    # The original manager fixture and timing markers are identical.
    original = old_setup(site).read_text()
    old = str(Path(compare.__file__).with_suffix(".php"))
    new = Path(__file__).with_suffix(".php")
    need(original.count(old) == 1 and new.resolve() == new and "'" not in str(new))
    file = site.dir / "price-map.php"
    with file.open("x") as out:
        out.write(original.replace(old, str(new)))
    return file


def measure():
    records = []

    def selection(raw, expected):
        # Two revisions per case on the private serial link. The shared harness
        # closes on an empty result and otherwise tests the old method name.
        n = len(records) * 2 + 1
        active = {"item": 10, "series": "ShopTrial", "sku": "LOC01", "seq": n}
        try:
            need(len(raw) <= 32768)
            token, state, sql = route.tap.peak.decode(raw)
            need(expected and token == expected and route.number(sql, 0))
            packet = board.advisory(state, n + 1)
            wire = route.encode(packet)
            cancel = device.should_close(
                device.f.parse(wire), active, compare.FOCUS, 99000
            )
            records.append(
                {"state": state, "board": packet, "sql": sql, "cancel": cancel}
            )
            return [] if cancel else ["unchanged"]
        except (ValueError, TypeError, KeyError, RecursionError):
            return []

    with (
        patch.object(compare, "sources", sources),
        patch.object(compare, "setup", setup),
        patch.object(compare, "selection", selection),
    ):
        doc = compare.measure()
    need(len(records) == len(doc["cases"]))
    for record, case in zip(records, doc["cases"], strict=True):
        need(record["state"] == case["read"][1])
        case["map"] = record
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())
