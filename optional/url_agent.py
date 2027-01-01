"""Offline replay of real Store API projections through local OpenClaw."""

import argparse
import hashlib
import importlib.util
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote, unquote, urlencode

from optional import skill_openclaw
from optional.return_agent import check, compact
from optional.woo import runtime
from optional.woo.lean import body

REPORT = runtime.ROOT / "results/url-agent.json"
STORE = REPORT.with_name("url-agent-store.json")
WORKER = Path(__file__).with_suffix(".cjs")
BASE = "id,permalink,sku,type"
FULL = BASE + ",prices,is_purchasable,is_in_stock,is_on_backorder,on_sale"
NESTED = FULL.replace(
    "prices",
    "prices.price,prices.currency_code,prices.currency_minor_unit,prices.price_range",
)
SIZES = (1, 10, 20, 25, 50, 100)
GROUPS = (
    1,
    4,
    5,
    6,
    7,
    8,
    10,
    12,
    15,
    16,
    17,
    18,
    20,
    22,
    23,
    24,
    25,
    26,
    28,
    29,
    30,
    32,
    35,
    36,
    37,
    38,
    40,
    50,
    100,
)
PANEL = ("full", "enroll", "old", "links", "flags", "thin", "dense")


def capture():
    php = Path(__file__).with_suffix(".php").resolve()
    entry = (runtime.HERE / "bootstrap.php").read_text()
    marker = "if ($role==='store_return')"
    check(entry.count(marker) == 1, "Unexpected entry point")
    include = "'" + str(php).replace("'", "\\'") + "'"
    code = entry.replace("__DIR__", repr(str(runtime.HERE))).replace(
        marker, "if ($role==='url_agent') require " + include + ";\n" + marker
    )
    with tempfile.TemporaryDirectory(prefix="ow-urls-", dir="/tmp") as tmp:
        path = Path(tmp)
        (path / "bootstrap.php").write_text(code)
        with patch.object(runtime, "HERE", path), runtime.store(bytecode=True) as ask:
            version = ask("versions")
            ids = ask("url_agent", op="seed")

            def read(fields, **kwargs):
                return ask("url_agent", op="read", fields=fields, **kwargs)

            enroll = read(BASE + ",on_sale", sizes=SIZES)
            mapped = {"wp" + str(n): read("id,link", slug=slugs(n)) for n in SIZES}
            slug = slugs(1)
            probes = {
                k: read(BASE, slug=v)
                for k, v in {
                    "encoded": slug,
                    "decoded": unquote(slug),
                    "english": "reading-light-001",
                }.items()
            }
            check(ask("url_agent", op="change") == {"changed": 3}, "No update")
            data = {
                "full": read(FULL, sizes=SIZES),
                "nested": read(NESTED),
                "enroll": enroll,
                "flags": read("id,sku,on_sale"),
                "thin": read(BASE + ",on_sale"),
                "links": read("id,permalink"),
                "old": read(FULL.replace(",permalink", "").replace(",on_sale", "")),
                "sales": read(FULL, sales=True),
                "budget": read(FULL, sales=True, limit="100000", stock=True),
            }
            check(
                ask("url_agent", op="dense") == {"changed": 97},
                "Incomplete price changes",
            )
            data.update(
                mapped,
                dense=read(FULL, sales=True),
                budget_dense=read(FULL, sales=True, limit="100000", stock=True),
            )
            return {
                "versions": version,
                "ids": ids,
                "pages": data,
                "slug": probes,
                "orders": ask("orders")["count"],
            }


def isolate(inputs):
    spec = importlib.util.spec_from_file_location("isolated", skill_openclaw.__file__)
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        (lab.SKILL / "inputs.json").write_text(
            json.dumps(inputs, separators=(",", ":"))
        )
        return lab.measure()


def fixture(store):
    pages = {k: v["data"] for k, v in store["pages"].items()}
    pages["early"] = pages["full"][1:]
    pages["collision"] = pages["full"][:-1] + [pages["full"][0]]
    pages["missing_first"] = pages["sales"][1:]
    pages["replacement"] = [dict(pages["budget"][0], sku="BOOK-NEW")]
    pages["repeat"] = pages["budget"] * 2
    routes = {}
    for key in pages:
        if key.startswith("wp"):
            n = int(key[2:])
            routes[key] = "/wp-json/wp/v2/product?" + urlencode(
                {
                    "slug": slugs(n),
                    "per_page": 100,
                    "_fields": "id,link",
                    "orderby": "id",
                    "order": "asc",
                }
            )
    modes = ("text", "markdown", "plain")
    calls = {}
    for k, items in pages.items():
        for cap in (4096, 20000):
            for mode in modes:
                calls[(k, 0, len(items), cap, mode)] = None
    for k in PANEL:
        for cap in (4096, 20000):
            for n in range(1, 51):
                for i in (0, 50):
                    for mode in ("text", "plain"):
                        calls[(k, i, n, cap, mode)] = None
            for n in GROUPS:
                for i in range(0, 100, n):
                    calls[(k, i, min(n, 100 - i), cap, "text")] = None

            def split(i, n, k=k, cap=cap):
                calls[(k, i, n, cap, "text")] = None
                if n > 1:
                    split(i, n // 2)
                    split(i + n // 2, n - n // 2)

            split(0, 100)
    return {"pages": pages, "calls": list(calls), "routes": routes}


def digest(value):
    return hashlib.sha256(value).hexdigest()


def check_store(store):
    check(
        store["orders"] == 0 and store["versions"]["woocommerce"] == "11.4.1",
        "Unexpected store",
    )
    ids = store["ids"]
    check(len(set(ids)) == 100 and sorted(ids) == ids, "Missing product")
    for k, r in (store["pages"] | store["slug"]).items():
        rows = r["data"]
        check(len(rows) == r["total"] and digest(body(rows)) == r["hash"], "Store body")
        tested = k in ("full", "enroll")
        check(
            set(r["checks"]) == ({"n" + str(n) for n in SIZES} if tested else set()),
            "Missing group",
        )
        if tested:
            for n in SIZES:
                check(
                    [digest(body(rows[i : i + n])) for i in range(0, 100, n)]
                    == r["checks"]["n" + str(n)],
                    "Group mismatch",
                )
    pages = {k: v["data"] for k, v in store["pages"].items()}
    check(pages["full"] == pages["nested"], "Nested response")
    for n in SIZES:
        check(
            pages["wp" + str(n)]
            == [{"id": r["id"], "link": r["permalink"]} for r in pages["enroll"][-n:]],
            "WP address changed",
        )
    check(
        [store["slug"][k]["total"] for k in ("english", "decoded", "encoded")]
        == [1, 0, 0],
        "Slug outcome",
    )
    for j, r in enumerate(pages["full"]):
        check(r["id"] == ids[j] and r["sku"] == f"BOOK-{j + 1:03d}", "Identity")
        check(
            r["type"] == "simple"
            and r["on_sale"] is (j in (0, 1, 99))
            and r["is_in_stock"] is (j != 1),
            "Condition",
        )
        check(
            r["prices"]["price"]
            == {0: "120000", 1: "90000", 99: "95000"}.get(j, "150000"),
            "Price",
        )
        check(
            pages["enroll"][j] == dict(pages["thin"][j], on_sale=False), "Registration"
        )
        for name in ("old", "thin", "links", "flags"):
            check(all(r[key] == v for key, v in pages[name][j].items()), "Projection")
        expected = (
            r
            if r["on_sale"]
            else dict(
                r,
                on_sale=True,
                prices=dict(r["prices"], price="120000", sale_price="120000"),
            )
        )
        check(expected == pages["dense"][j], "Dense sale")
    check(
        pages["sales"] == [r for r in pages["full"] if r["on_sale"]]
        and pages["budget"] == pages["budget_dense"] == pages["full"][-1:],
        "Seller filters",
    )


def urls():
    """Synthetic public addresses, independently of database identifiers or prices."""
    return [
        "http://offerwatch.invalid/product/"
        + quote(
            ("reading-light-" if n <= 50 else "무선-독서등-탁상용-") + f"{n:03d}"
        ).lower()
        + "/"
        for n in range(1, 101)
    ]


def slugs(n):
    return ",".join(url.rstrip("/").split("/")[-1] for url in urls()[-n:])


def register(requested, rows):
    by_url = {row["permalink"]: row for row in rows}
    if (
        len(by_url) != len(rows)
        or len(set(requested)) != len(requested)
        or set(requested) != set(by_url)
        or len({r["id"] for r in rows}) != len(rows)
        or len({r["sku"] for r in rows}) != len(rows)
        or any(
            r["type"] != "simple" or not r["sku"] or r["on_sale"] is not False
            for r in rows
        )
    ):
        return None
    return [by_url[url] for url in requested]


def candidates(watches, rows, *, complete=False):
    """Known complete registration, possibly a filtered follow-up. No positional join."""
    expected = {r["id"]: (r["permalink"], r["sku"], r["type"]) for r in watches}
    seen = set()
    matches = []
    if len(expected) != len(watches) or len({r["permalink"] for r in watches}) != len(
        watches
    ):
        return None
    for r in rows:
        pid = r["id"]
        if pid in seen or expected.get(pid) != (r["permalink"], r["sku"], r["type"]):
            return None
        seen.add(pid)
        p = r["prices"]
        if (
            r["type"] != "simple"
            or p["currency_code"] != "KRW"
            or p["currency_minor_unit"] != 0
            or p["price_range"] is not None
        ):
            return None
        if (
            r["on_sale"] is True
            and r["is_in_stock"] is True
            and r["is_purchasable"] is True
            and r["is_on_backorder"] is False
            and 0 < int(p["price"]) <= 100000
        ):
            matches.append(pid)
    return matches if not complete or seen == set(expected) else None


def loose(text):
    """Count complete objects before the first incomplete object in an array prefix."""
    decoder = json.JSONDecoder()
    pos = 1
    rows = []
    while pos < len(text):
        while pos < len(text) and text[pos] in " \n\t,":
            pos += 1
        try:
            item, pos = decoder.raw_decode(text, pos)
        except ValueError:
            break
        rows.append(item)
    return rows


def replay(store, raw):
    check_store(store)
    f = fixture(store)
    check(raw["node"] == "24.19.0", "Node version")
    records = {}
    counts = {}
    pages = f["pages"]
    for key, row in zip(f["calls"], raw["out"], strict=True):
        k, i, n, cap, mode = key
        rows = pages[k][i : i + n]
        text = (
            body(rows).decode()
            if mode == "plain"
            else json.dumps(rows, indent=2, ensure_ascii=False)
        )
        inline, length, cut, *reads = row
        check(
            cut is (len(text) + 313 > cap)
            and length == (cap if cut else len(text) + 313),
            "Wrapper length",
        )
        check(inline == (cap - 471 if cut else len(text)), "Visible length")
        check(bool(reads) == (cut and n == 100), "Missing spill")
        if reads:
            check(
                all(type(x) is int and 0 < x <= 51200 for x in reads)
                and sum(reads) + len(reads) - 1 == len(text) + 313,
                "Incomplete saved page",
            )
        records[key] = row
        if i == 0 and n == len(pages[k]) and mode == "text":
            prefix = loose(text[:inline])
            counts.setdefault(k, {})[str(cap)] = {
                "wrapper": length,
                "full_chars": len(text) + 313,
                "visible_objects": len(prefix),
                "truncated": cut,
                "read_calls": len(reads),
                "visible_sales": [r["id"] for r in prefix if r.get("on_sale")],
            }
    sweeps = {}
    for k in PANEL:
        sweeps[k] = {}
        for cap in (4096, 20000):
            groups = {}
            for n in GROUPS:
                chunks = [(j, min(n, 100 - j)) for j in range(0, 100, n)]
                ok = [(j, c) for j, c in chunks if not records[k, j, c, cap, "text"][2]]
                groups[str(n)] = [
                    len(chunks),
                    sum(c for j, c in ok),
                    any(j + c == 100 for j, c in ok),
                ]
            widths = {}
            for i, lang in ((0, "english"), (50, "korean")):
                widths[lang] = {
                    m: sum(not records[k, i, n, cap, m][2] for n in range(1, 51))
                    for m in ("text", "plain")
                }

            def halve(i, n, k=k, cap=cap):
                if not records[k, i, n, cap, "text"][2]:
                    return 1
                check(n > 1, "Single product lost")
                return 1 + halve(i, n // 2) + halve(i + n // 2, n - n // 2)

            sweeps[k][str(cap)] = {
                "largest_tested_all": max(
                    int(n) for n, r in groups.items() if r[1] == 100
                ),
                "groups": groups,
                "prefix_max_50": widths,
                "halve": halve(0, 100),
            }
    watches = register(urls()[::-1], pages["enroll"])
    check(watches is not None, "Missing enrollment")
    choices = {
        k: candidates(
            watches,
            pages[k],
            complete=k in ("full", "dense", "early", "collision"),
        )
        for k in (
            "full",
            "dense",
            "sales",
            "budget",
            "budget_dense",
            "early",
            "collision",
            "missing_first",
            "replacement",
            "repeat",
        )
    }
    routes = {}
    for cap in (4096, 20000):
        for follow in ("full", "sales", "budget", "dense", "budget_dense"):
            for policy in ("inline", "spill", "split"):
                gets = reads = chars = 0
                complete = True
                for stage in ("enroll", follow):
                    size = len(pages[stage])
                    if policy == "split" and size == 100:
                        size = sweeps[stage][str(cap)]["largest_tested_all"]
                    for i in range(0, len(pages[stage]), size):
                        row = records[
                            stage, i, min(size, len(pages[stage]) - i), cap, "text"
                        ]
                        gets += 1
                        chars += row[1]
                        if row[2]:
                            if policy == "spill" and len(row) > 3:
                                reads += len(row) - 3
                                chars += sum(row[3:])
                            else:
                                complete = False
                routes[f"{cap}/{follow}/{policy}"] = [
                    gets,
                    reads,
                    chars,
                    choices[follow] if complete else None,
                ]
    return {
        "openclaw": skill_openclaw.VERSION,
        "worker": digest(WORKER.read_bytes()),
        "store": digest(compact(store).encode()),
        "calls": digest(compact(f["calls"]).encode()),
        "GETs": len(records),
        "truncated": sum(r[2] for r in records.values()),
        "read_calls": sum(len(r) - 3 for r in records.values()),
        "request_chars": {k: len(v) for k, v in f["routes"].items()},
        "whole_pages": counts,
        "sweeps": sweeps,
        "shortlists": choices,
        "paths": routes,
        "capture": raw,
    }


def verify(store, result):
    check(
        compact(result) == compact(replay(store, result["capture"])),
        "Digest or score mismatch",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--new-store", action="store_true")
    args = parser.parse_args()
    store = capture() if args.new_store else json.loads(STORE.read_bytes())
    if args.new_store or args.measure:
        result = replay(store, isolate(fixture(store)))
        if args.new_store:
            STORE.write_text(json.dumps(store, separators=(",", ":")) + "\n")
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
        verify(store, result)
    print({k: result[k] for k in ("GETs", "truncated", "read_calls", "shortlists")})


if __name__ == "__main__":
    main()
