"""Re-run the short-response comparisons on eight newly generated catalogs."""

import json
import random
import zlib
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstgrid_extract_groups as groups

PLAN = groups.live.ROOT / "research/catch-renew-firstgrid-extract-holdout.ko.md"
ORIGINAL = groups.sources
need, sha, grid = groups.need, groups.sha, groups.grid


def sources():
    return ORIGINAL() | {
        str(p.resolve().relative_to(groups.live.ROOT)): sha(p.read_bytes())
        for p in [PLAN, Path(__file__)]
    }


def catalog(index):
    need(index in range(8))
    gen = random.Random(358000 + index)
    rows = groups.live.offers(100)
    for row in rows:
        token = "".join(
            gen.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
            for _ in range(gen.randint(6, 29))
        )
        row["sku"] = f"G{index}-{token}"
        row["name"] += "".join(
            gen.choice(
                (
                    " 가벼운",
                    " 여행용",
                    " 면 소재",
                    " 수납형",
                    " 외출용",
                    " 미니",
                    " 손잡이",
                )
            )
            for _ in range(gen.randint(0, 12))
        )
    return grid.checked(rows)


def fixtures():
    for index in range(8):
        rows = catalog(index)
        yield f"{index}/full/0", rows, grid.render(rows, "plain")
        yield f"{index}/short/0", rows, groups.compact(rows)
        for width in (16, 32):
            sections = defaultdict(list)
            for row in rows:
                sections[zlib.crc32(row["sku"].encode()) % width].append(row)
            for slot, selected in sorted(sections.items()):
                yield f"{index}/sku{width}/{slot}", selected, groups.compact(selected)


def measure():
    with (
        patch.object(groups, "sources", sources),
        patch.object(groups, "fixtures", fixtures),
        patch.object(groups.live.reader, "CAPS", (1536,)),
    ):
        return groups.measure()


if __name__ == "__main__":
    payload = (
        json.dumps(measure(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    dest = groups.live.WORK / (sha(payload) + ".json")
    dest.write_bytes(payload)
    print(dest.relative_to(groups.live.ROOT))
