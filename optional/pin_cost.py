"""Hold Woo product changes fixed across URL batch sizes. No internet or scheduling."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, unquote

from tools.sale_times import require

from .pin_live import CATALOG, LINKS, PATH, SITE, query, shop, url_woo

DEST = PATH.with_name("pin-cost.json")
WIDTHS = (1, 5, 10, 25, 50, 100)


def token(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def normalize(rows):
    return sorted(rows, key=lambda r: r["id"])


def collect():
    groups = {}
    with shop() as (ask, idx), ThreadPoolExecutor(max_workers=4) as pool:
        original = list(idx["rows"].values())
        ids = [r["id"] for r in original]
        slugs = [quote(unquote(r["url"].strip("/").split("/")[-1])) for r in original]
        wc = CATALOG + "?per_page=100&_fields=" + url_woo.FIELDS
        wp = LINKS + "?per_page=100&_fields=id,link&slug="
        for phase in ["links", "base", "first", "confirm"]:
            if phase == "first":
                require(ask("pin", op="drop", ids=ids)["changed"] == ids)
            if phase == "confirm":
                require(ask("pin", op="withdraw", ids=ids)["changed"] == ids[:3])
            if phase == "links":
                values = slugs
                prefix = wp
            else:
                values = list(map(str, ids[:80] if phase == "confirm" else ids))
                prefix = (
                    wc
                    + ("&orderby=include" if phase == "confirm" else "")
                    + "&include="
                )
            groups[phase] = {}
            for width in reversed(WIDTHS):
                paths = [
                    prefix + ",".join(values[i : i + width])
                    for i in range(0, len(values), width)
                ]
                blocks = list(pool.map(lambda path: query(ask, path), paths))
                rows = normalize([row for b in blocks for row in json.loads(b)])
                groups[phase][str(width)] = {
                    "calls": len(paths),
                    "paths": sum(map(len, paths)),
                    "body": sum(map(len, blocks)),
                    "digest": token(rows),
                    "items": len(rows),
                }
                if width == 100:
                    groups[phase][str(width)]["rows"] = rows
                else:
                    require(groups[phase]["100"]["rows"] == rows)
            print(phase, flush=True)
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "groups": groups,
        }


def summary(data):
    groups = data["groups"]
    require(
        list(groups) == ["links", "base", "first", "confirm"] and not data["orders"]
    )
    require(all(set(q) == set(map(str, WIDTHS)) for q in groups.values()))
    rows = [q["100"]["rows"] for q in groups.values()]
    links, base, first, confirm = rows
    require([len(q) for q in rows] == [100, 100, 100, 80])
    require(
        all(
            r["link"] == s["permalink"]
            and r["id"] == s["id"]
            and r["link"].startswith(SITE + "/product/")
            for r, s in zip(links, base, strict=True)
        )
    )
    approved = {r["id"]: r for r in base}
    require(len(approved) == 100 and all(r["prices"]["price"] == "97000" for r in base))

    def matches(r):
        source = approved[r["id"]]
        return all(source[k] == r[k] for k in ("id", "sku", "type", "permalink")) and (
            r["prices"]["price"] == "94000"
            and r["is_in_stock"]
            and r["is_purchasable"]
            and not r["is_on_backorder"]
        )

    low = [r["id"] for r in first if matches(r)]
    ok = [r["id"] for r in confirm if matches(r)]
    require(low == [r["id"] for r in confirm] and ok == low[3:])
    out = {}
    for n in WIDTHS:
        parts = [p[str(n)] for p in groups.values()]
        for sample, reference in zip(parts, rows, strict=True):
            require(
                sample["digest"] == token(reference)
                and sample["items"] == len(reference)
                and sample["calls"] == (len(reference) + n - 1) // n
            )
        out[n] = {
            field: sum(p[field] for p in parts) for field in ("calls", "paths", "body")
        }
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = collect() if args.measure else json.loads(DEST.read_bytes())
    print(summary(data))
    if args.measure:
        DEST.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
