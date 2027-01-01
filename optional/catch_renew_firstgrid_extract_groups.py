"""How many individual watches can read the right facts from one short response?"""

import html
import json
import zlib
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstgrid_extract_live as live

need, sha, grid = live.need, live.sha, live.grid
PLAN = live.ROOT / "research/catch-renew-firstgrid-extract-groups.ko.md"
SETS = ("original", "stride", "long")
LABELS = "상품 번호 · SKU · 원화 가격 · 재고 · 시작 · 종료 · 이름"


def sources():
    return live.sources() | {
        str(p.resolve().relative_to(live.ROOT)): sha(p.read_bytes())
        for p in [PLAN, Path(__file__)]
    }


def catalog(name):
    need(name in SETS)
    rows = live.offers(100)
    if name == "stride":
        rows = [row | {"id": 701 + 8 * i} for i, row in enumerate(rows)]
    if name == "long":
        rows = [
            row
            | {
                "name": row["name"]
                + " · 지퍼가 달린 안주머니, 긴 손잡이와 짧은 손잡이를 함께 갖춘 가벼운 면 소재 대형 가방"
            }
            for row in rows
        ]
    return rows


def compact(rows):
    grid.checked(rows)
    days = {grid.stamp(r[k])[:10] for r in rows for k in ("start", "stop")}
    need(len(days) == 1)
    header = grid.HEADER.split("<p>")[0]
    header += f"<p>UTC {days.pop()} · {LABELS}</p>\n"
    lines = []
    for row in rows:
        stock = "있음" if row["stock"] else "품절"
        t1, t2 = (grid.stamp(row[k])[11:-1] for k in ("start", "stop"))
        lines.append(
            f"<p>{row['id']} · {row['sku']} · {row['price']:,}원 · {stock} · {t1} · {t2} · {html.escape(row['name'])}</p>"
        )
    return header + "\n".join(lines) + "\n" + grid.FOOTER


def group(row, mode):
    need(mode in ("all", "id", "sku"))
    if mode == "all":
        return 0
    if mode == "id":
        return row["id"] % 16
    return zlib.crc32(row["sku"].encode()) % 16


def fixtures():
    for name in SETS:
        for mode in ("all", "id", "sku"):
            groups = defaultdict(list)
            for row in catalog(name):
                groups[group(row, mode)].append(row)
            for number, rows in sorted(groups.items()):
                yield f"{name}/{mode}/full/{number}", rows, grid.render(rows, "plain")
                if mode != "id":
                    yield f"{name}/{mode}/short/{number}", rows, compact(rows)


def measure():
    live.WORK.mkdir(exist_ok=True, parents=True)
    sig = sources()
    frames = list(fixtures())
    texts = {}
    pages = []
    versions = {"openclaw": live.reader.skill_openclaw.VERSION}
    for start in range(0, len(frames), 40):
        part = frames[start : start + 40]
        with patch.object(live.reader, "WORK", live.WORK):
            response = live.reader.openclaw([page for _, _, page in part])
        need(versions.setdefault("node", response["node"]) == response["node"])
        for name, _, raw in part:
            pages.append(
                {
                    "name": name,
                    "source": sha(raw),
                    "bytes": len(raw.encode()),
                    "fetch": [],
                }
            )
        for obs in response["out"]:
            ref = pages[start + obs.pop("i")]
            need(obs.pop("bytes") == ref["bytes"] and obs["gets"] == 1)
            need(obs.pop("actual") == obs["mode"])
            for key in ("text", "saved"):
                value = obs[key]
                if value is not None:
                    need(type(value) is str and len(value) > 0)
                    obs[key] = sha(value)
                    need(texts.setdefault(obs[key], value) == value)
            ref["fetch"].append(obs)
        print("pages", len(pages), "of", len(frames), flush=True)
    need(sig == sources() and frames == list(fixtures()))
    return {"sources": sig, "versions": versions, "pages": pages, "texts": texts}


if __name__ == "__main__":
    payload = (
        json.dumps(measure(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    dest = live.WORK / (sha(payload) + ".json")
    dest.write_bytes(payload)
    print(dest.relative_to(live.ROOT))
