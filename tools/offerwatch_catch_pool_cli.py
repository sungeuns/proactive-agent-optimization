"""Run a local multi-agent comparison using the public group and one private quote per caller."""

import asyncio
import sys
import zipfile

from tools import offerwatch_catch_notice_cli as original
from tools import offerwatch_catch_pool_wave as wave

pool = wave.pool
w, need = pool.w, pool.need


def estimate(*, groups, watches):
    """One simultaneous round. Return counts only, never identifiers or personal limits."""
    need(type(groups) is list and 1 <= len(groups) <= 256)
    need(type(watches) is list and 1 <= len(watches) <= 256)

    def checked(names):
        need(type(names) is list and "0" not in names)
        return tuple(pool.notice.catalog.scope(names))

    pages = list(map(checked, groups))
    index = {s: i for i, page in enumerate(pages) for s in page}
    need(len({s.lower() for s in index}) == sum(map(len, pages)))
    subscribers = list(map(checked, watches))
    used = set()
    downloads = 0
    for skus in subscribers:
        need(set(skus) <= index.keys())
        selected = {index[s] for s in skus}
        downloads += len(selected)
        used.update(selected)
    return {
        "agents": len(subscribers),
        "individual_reads": len(subscribers),
        "identical_reads": len(set(subscribers)),
        "shared_reads": len(used),
        "private_items": sum(map(len, subscribers)),
        "shared_items": sum(len(pages[i]) for i in used),
        "without_shared_host": downloads,
    }


async def demo(data):
    ids = data["approved"]
    calls = []

    async def fetch(path):
        calls.append(path)
        return pool.Origin("lab", path, w.encode(data["products"]).encode(), True, 200)

    group = wave.ReadyGroup(
        "lab", ids, fetch, clock=lambda: data["now_ms"], release_at=6
    )

    async def one(s):
        entry = data["entries"][s]
        result = await pool.check(
            group,
            store="lab",
            product_id=ids[s],
            consent=lambda: True,
            bill=entry["bill"],
            verified=entry["verified"],
            guard=lambda: entry["guard"],
        )
        return result["status"]

    try:
        answers = await asyncio.gather(*(one(s) for s in sorted(ids)))
        return {
            "simulation": True,
            "agents": len(ids),
            "checks": answers,
            "reads": len(calls),
            "orders": 0,
            "sent": 0,
        }
    finally:
        await group.close()


def main():
    if sys.argv[1:2] != ["pool"]:
        return original.main()
    try:
        args = sys.argv[2:]
        if args == ["demo"]:
            with zipfile.ZipFile(sys.argv[0]) as z:
                data = original.read(z.read("notice.json"))
            output = asyncio.run(demo(data))
        elif args == ["example"]:
            output = {
                "groups": [["A", "B", "C"], ["D", "E"]],
                "watches": [["A"], ["B"], ["A", "D"], ["D", "E"]],
            }
        else:
            need(args == ["estimate"])
            obj = original.read(sys.stdin.buffer.read(original.LIMIT + 1))
            w.fields(obj, "groups", "watches")
            output = estimate(**obj)
        print(w.encode(output))
        return 0
    except (
        KeyError,
        ValueError,
        TypeError,
        RecursionError,
        OverflowError,
        OSError,
        zipfile.BadZipFile,
    ):
        print(w.encode({"status": "hold"}))
        return 2
