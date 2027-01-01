"""Measure URL identity and discovery against WooCommerce in a disposable guest store."""

import argparse
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlencode, urlsplit

from .woo import runtime

REPORT = runtime.ROOT / "results/url-woo.json"
SINGLE = REPORT.with_name("url-woo-single.json")
HOST = "http://offerwatch.invalid"
FIELDS = "id,sku,permalink,type,prices,is_purchasable,is_in_stock,is_on_backorder"
SEEDS = {
    "ascii": "lamp-42",
    "mixed": "lamp-한글42",
    "collision": "lamp-42",
    "korean": "전등",
    "digits": "2026",
    "zero": "0",
    "blank": "no-sku",
    "numeric_id": "@id",
    "dashes": "12-34",
    "digit_sku": "sku-zero",
}
ROUTE = "/wc/store/v1/products"
ENTRY = """
if ($role==='url_woo' && isset($input['uri'])) {
    $uri=$input['uri'];
    if (!str_starts_with($uri,'/') || str_starts_with($uri,'//') || strlen($uri)>6000) exit(1);
    $_SERVER['REQUEST_URI']=$uri;
    $_SERVER['QUERY_STRING']=parse_url($uri,PHP_URL_QUERY) ?? '';
    parse_str($_SERVER['QUERY_STRING'],$_GET);
    $_REQUEST=$_GET;
}
"""


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


@contextmanager
def shop():
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    role = "if ($role==='url_woo') {require __DIR__.'/../url_woo.php'; ow_reply(uw_run($input));}\n"
    for marker, body in [
        ("if ($role==='store_return')", role),
        ("$_SERVER['REMOTE_ADDR']='127.0.0.1';", ENTRY),
    ]:
        check(source.count(marker) == 1, "wrong bootstrap")
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            yield lambda op, **kwargs: ask("url_woo", op=op, **kwargs)


def seeds(n):
    slugs = SEEDS | {f"bulk{i:03}": f"light-{i:03}" for i in range(1, n + 1)}
    return {
        k: {
            "slug": v,
            "sku": ""
            if k == "blank"
            else ("0" if k == "digit_sku" else "L-" + k.upper()),
        }
        for k, v in slugs.items()
    }


WP = "/wp/v2/product"


def uri(url):
    check(url.startswith(HOST + "/"), "unexpected origin")
    return url.removeprefix(HOST)


class Head(HTMLParser):
    """Retain only identity-bearing attributes. No cookies, nonce fields or sessions."""

    def __init__(self):
        super().__init__()
        self.signals = {}
        self.related = []

    def handle_starttag(self, tag, attrs):
        p = dict(attrs)

        def add(k, v):
            self.signals.setdefault(k, []).append(v)

        if tag == "link":
            kind = p.get("rel")
            if kind in ("shortlink", "canonical", "https://api.w.org/") or (
                kind == "alternate" and p.get("type") == "application/json"
            ):
                add(kind, p.get("href"))
        if tag == "body":
            for v in p.get("class", "").split():
                if v.startswith("postid-"):
                    add("postid", int(v[7:]))
        if tag == "button" and p.get("name") == "add-to-cart":
            add("button", p["value"])
        if "data-product_id" in p:
            self.related.append(p["data-product_id"])


def read_page(ask, url):
    info = ask("page", uri=uri(url))
    if "html" not in info:
        return {"url": url, **info}
    html = info.pop("html")
    head = Head()
    head.feed(html)
    head.close()
    graphs = [
        json.loads(s)
        for s in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL
        )
    ]
    products = [
        {k: r.get(k) for k in ("@id", "url", "sku")}
        for g in graphs
        for r in g.get("@graph", [])
        if r.get("@type") == "Product"
    ]
    return {
        "url": url,
        **info,
        "head": head.signals,
        "jsonld": products,
        "related": head.related,
    }


def request(ask, idx, path, params):
    url = idx["root"] + path.lstrip("/")
    query = urlencode(params, safe=",")
    target = uri(url) + ("&" if "?" in url else "?") + query
    info = ask("rest", uri=target)
    body = info.pop("rows")
    if info["status"] != 200:
        return {"uri": target, **info, "error": body.get("code")}
    single = isinstance(body, dict)
    rows = [body] if single else body
    # Compress repeated identical price and availability fields, retaining the exact decoded values.
    keys = ("id", "link", "sku", "permalink", "slug")
    projected = []
    common = None
    for row in rows:
        static = {k: v for k, v in row.items() if k not in keys}
        if common is None:
            common = static
        check(static == common, "nonuniform sample price or field set")
        projected.append({k: v for k, v in row.items() if k in keys})
    return {
        "uri": target,
        **info,
        "single": single,
        "common": common,
        "rows": projected,
    }


def collect(pool, tasks):
    futures = {key: pool.submit(fn, *args) for key, (fn, *args) in tasks.items()}
    return {key: f.result() for key, f in futures.items()}


def malformed(idx, style):
    p = idx["rows"]["ascii"]["url"]
    urls = {
        "page": idx["page"],
        "near": p.replace("lamp-42", "lamp-4"),
        "absent": p.replace("lamp-42", "unrelated-5000"),
        "literal_zero": p.replace("lamp-42", "0"),
    }
    if style == "plain":
        urls.update(
            wrong=HOST + "/?name=lamp-42", wrong_type=HOST + "/?product_cat=lamp-42"
        )
    else:
        urls.update(
            wrong=HOST + "/other/lamp-42/",
            wrong_type=HOST + "/product-category/lamp-42/",
        )
    if style == "category":
        urls.update(
            wrong_parent=HOST + "/shop/spare/lamp-42/",
            missing_parent=HOST + "/shop/lamp-42/",
        )
    return urls


def slug_from_url(url):
    bits = urlsplit(uri(url))
    if bits.path == "/" and bits.query.startswith("product="):
        return bits.query.removeprefix("product=")
    return bits.path.rstrip("/").rsplit("/", 1)[-1]


def include_from_links(rows, links):
    items = []
    for row in rows:
        matches = [link["id"] for link in links if link.get("link") == row["url"]]
        check(len(matches) == 1, "unresolved WP link")
        items.append(matches[0])
    check(len(items) == len(set(items)) == len(links), "non-unique WP identity")
    return {"_fields": FIELDS, "per_page": 100, "include": ",".join(map(str, items))}


def compare(ask, pool, idx, style):
    rows = idx["rows"]
    slugs = [slug_from_url(r["url"]) for r in rows.values()]
    raw = ",".join(slugs)
    text = unquote(raw)
    wc = {"per_page": 100, "_fields": FIELDS}
    wp = {"per_page": 100, "_fields": "id,link"}
    controls = malformed(idx, style)
    check(not set(controls).intersection(rows), "control label already used")
    pages = collect(
        pool,
        {k: (read_page, ask, r["url"]) for k, r in rows.items()}
        | {k: (read_page, ask, u) for k, u in controls.items()},
    )
    tasks = {
        "woo": (ROUTE, wc | {"slug": text}),
        "wp": (WP, wp | {"slug": text}),
        "woo_encoded": (ROUTE, wc | {"slug": raw}),
        "wp_encoded": (WP, wp | {"slug": raw}),
        "wp_slugs": (WP, wp | {"_fields": "id,link,slug", "slug": text}),
        "woo_slugs": (
            ROUTE,
            wc
            | {
                "_fields": "id,sku,slug,permalink",
                "include": ",".join(str(r["id"]) for r in rows.values()),
            },
        ),
        "wrong_slug": (ROUTE, wc | {"slug": "unrelated-5000"}),
        "zero": (ROUTE, {"_fields": FIELDS, "slug": "0"}),
        "blank": (ROUTE, wc | {"slug": "no-sku"}),
        "wp_zero": (WP, wp | {"slug": "0"}),
        "wp_link": (WP + "/" + str(rows["mixed"]["id"]), {"_fields": "id,link"}),
    }
    for key in ("mixed", "korean"):
        slug = rows[key]["slug"]
        tasks[key] = (ROUTE, wc | {"slug": unquote(slug)})
        tasks[key + "_encoded"] = (ROUTE, {"_fields": FIELDS, "slug": slug})
    for key, r in rows.items():
        tasks["direct_" + key] = (ROUTE + "/" + r["slug"], {"_fields": FIELDS})
    (root,) = pages["ascii"]["head"]["https://api.w.org/"]
    check(idx["root"] == root, "missing advertised REST root")
    discovery = {"root": root}
    api = collect(
        pool, {k: (request, ask, discovery, *args) for k, args in tasks.items()}
    )
    api["include"] = request(
        ask, discovery, ROUTE, include_from_links(rows.values(), api["wp"]["rows"])
    )
    print(style, [(k, p["status"], p.get("id")) for k, p in pages.items()], flush=True)
    print(
        [(k, a["status"], len(a.get("rows", []))) for k, a in api.items()], flush=True
    )
    return {"index": idx, "pages": pages, "api": api}


def bulk(ask, pool, idx):
    # Two disjoint runs make accidental joins by response order visible.
    data = list(idx["rows"].values())
    data = data[::2] + data[1::2][::-1]
    slugs = [slug_from_url(r["url"]) for r in data]
    wc = {"_fields": FIELDS, "per_page": 100, "slug": ",".join(slugs[:100])}
    wp = wc | {"_fields": "id,link"}
    whole = {"slug": ",".join(slugs)}
    calls = {
        "default": (ROUTE, {"_fields": FIELDS, "slug": wc["slug"]}),
        "woo100": (ROUTE, wc),
        "wp100": (WP, wp),
        "asc": (ROUTE, wc | {"order": "asc", "orderby": "slug"}),
        "woo101": (ROUTE, wc | whole | {"per_page": 101}),
        "wp101": (WP, wp | whole | {"per_page": 101}),
        "page1": (ROUTE, wc | whole),
        "page2": (ROUTE, wc | whole | {"page": 2}),
    }
    result = collect(pool, {k: (request, ask, idx, *args) for k, args in calls.items()})
    result["include"] = request(
        ask, idx, ROUTE, include_from_links(data[:100], result["wp100"]["rows"])
    )
    print(
        "bulk",
        [(k, a["status"], len(a.get("rows", []))) for k, a in result.items()],
        flush=True,
    )
    return {"input": data, "api": result}


def measure():
    with shop() as ask, ThreadPoolExecutor(max_workers=4) as pool:
        ids = ask("seed", seeds=seeds(101))
        main = {k: ids[k] for k in SEEDS}
        report = {}
        for style in ("plain", "normal", "category"):
            if style != "plain":
                ask("style", style=style)
            idx = ask("index", ids=main)
            report[style] = compare(ask, pool, idx, style)
        idx = ask("index", ids={k: v for k, v in ids.items() if k not in main})
        report["bulk"] = bulk(ask, pool, idx)
        ask("rename")
        idx = ask("index", ids={k: ids[k] for k in ("ascii", "dashes")})
        old = report["category"]["index"]["rows"]["ascii"]["url"]
        report["reuse"] = {
            "index": idx,
            "page": read_page(ask, old),
            "woo": request(ask, idx, ROUTE, {"_fields": FIELDS, "slug": "lamp-42"}),
            "old_id": request(
                ask, idx, ROUTE, {"_fields": FIELDS, "include": str(ids["ascii"])}
            ),
        }
        return report


def matches(page, wp, woo):
    """Replay this unmodified theme's anonymous evidence. No privileged WP state."""
    if page["status"] != 200 or woo["status"] != 200 or wp["status"] != 200:
        return None
    url = page["url"]
    hits = [row for row in wp["rows"] if row["link"] == url]
    candidates = [row for row in woo["rows"] if row["permalink"] == url]
    if len(hits) != 1 or len(candidates) != 1:
        return None
    target = candidates[0]
    pid = hits[0]["id"]
    if (
        target["id"] != pid
        or not target["sku"]
        or woo["common"].get("type") != "simple"
    ):
        return None
    head = page["head"]
    roots = head.get("https://api.w.org/", [])
    if len(roots) != 1 or roots[0] not in (
        HOST + "/wp-json/",
        HOST + "/index.php?rest_route=/",
    ):
        return None
    if (
        head.get("canonical") != [url]
        or head.get("shortlink") != [HOST + f"/?p={pid}"]
        or head.get("postid") != [pid]
        or head.get("button") != [str(pid)]
        or head.get("alternate") != [roots[0] + f"wp/v2/product/{pid}"]
    ):
        return None
    return target


def check_join(rows, wp, woo):
    query = include_from_links(rows, wp["rows"])
    check(woo["uri"].endswith(urlencode(query, safe=",")), "include IDs differ from WP")
    check(
        wp["status"] == woo["status"] == 200 and len(woo["rows"]) == len(rows),
        "incomplete retrieval",
    )
    check(
        set(woo["common"]) == set(FIELDS.split(",")) - {"id", "sku", "permalink"},
        "projected fields",
    )
    check(
        woo["common"]["type"] == "simple"
        and woo["common"]["prices"]["price"] == "97000"
        and woo["common"]["is_in_stock"]
        and woo["common"]["is_purchasable"]
        and not woo["common"]["is_on_backorder"],
        "fixture mismatch",
    )
    for row in rows:
        check({"id": row["id"], "link": row["url"]} in wp["rows"], "wrong WP link")
        check(
            {"id": row["id"], "sku": row["sku"], "permalink": row["url"]}
            in woo["rows"],
            "wrong store item",
        )


def grade(data):
    summary = {}
    for style in ("plain", "normal", "category"):
        arm = data[style]
        idx, api, pages = arm["index"], arm["api"], arm["pages"]
        rows = idx["rows"]
        check(
            set(rows) == set(SEEDS)
            and set(pages) == set(rows) | set(malformed(idx, style)),
            "missing case",
        )
        check_join(rows.values(), api["wp"], api["include"])
        counts = {
            "pages": 0,
            "ready": 0,
            "woo": 0,
            "direct": 0,
            "direct_wrong": 0,
            "related_wrong": 0,
            "jsonld_exact": 0,
            "redirects": 0,
        }
        for key, row in rows.items():
            url, pid, sku = row["url"], row["id"], row["sku"]
            check(row["slug"] == slug_from_url(url), "wrong slug")
            check(
                {"id": pid, "link": url, "slug": row["slug"]} in api["wp_slugs"]["rows"]
                and {"id": pid, "sku": sku, "permalink": url, "slug": row["slug"]}
                in api["woo_slugs"]["rows"],
                "slug mismatch",
            )
            check(
                {"id": pid, "link": url} in api["wp_encoded"]["rows"],
                "wrong encoded link",
            )
            expected = {"id": pid, "sku": sku, "permalink": url}
            direct = api["direct_" + key]
            counts["woo"] += expected in api["woo"]["rows"]
            counts["direct"] += direct.get("rows") == [expected]
            counts["direct_wrong"] += direct["status"] == 200 and direct["rows"] != [
                expected
            ]
            page = pages[key]
            check(page["url"] == url, "changed canonical fixture")
            candidate = matches(page, api["wp"], api["include"])
            if page["status"] == 200:
                check(page["id"] == pid and page["product"], "not the intended product")
                counts["pages"] += 1
                counts["related_wrong"] += bool(
                    page["related"] and page["related"][0] != str(pid)
                )
                check(
                    len(page["jsonld"]) == 1 and page["jsonld"][0]["url"] == url,
                    "missing schema",
                )
                counts["jsonld_exact"] += page["jsonld"][0]["sku"] == sku
                check(candidate == (expected if sku else None), "unexpected replay")
            else:
                check(
                    page["status"] == 404 and candidate is None,
                    "unexpected page status",
                )
            counts["ready"] += candidate is not None
        for key, url in malformed(idx, style).items():
            page = pages[key]
            check(
                page["url"] == url
                and not page.get("product")
                and matches(page, api["wp"], api["include"]) is None,
                "wrong path accepted",
            )
            counts["redirects"] += page["status"] == 301
        summary[style] = counts
    rows, api = data["bulk"]["input"], data["bulk"]["api"]
    expected = [r["id"] for r in rows]
    check(len(set(expected)) == len(expected) == 101, "wrong bulk sample")
    check_join(rows[:100], api["wp100"], api["include"])
    check(
        all(
            api[k]["status"] == 400 and api[k]["error"] == "rest_invalid_param"
            for k in ("woo101", "wp101")
        ),
        "page cap",
    )
    check(
        len(api["default"]["rows"]) == 10
        and api["default"]["headers"]["X-WP-Total"] == 100,
        "missing default page",
    )
    pages = api["page1"]["rows"] + api["page2"]["rows"]
    check(sorted(x["id"] for x in pages) == sorted(expected), "pagination gap")
    counts = {}
    for k in ("woo100", "wp100", "asc", "include"):
        observed = [r["id"] for r in api[k]["rows"]]
        check(sorted(observed) == sorted(expected[:100]), "wrong set")
        counts[k] = sum(a != b for a, b in zip(observed, expected[:100], strict=True))
    summary["wrong_if_zipped"] = counts
    old = data["category"]["index"]["rows"]["ascii"]
    reuse = data["reuse"]
    current = reuse["woo"]["rows"][0]
    check(
        reuse["page"]["url"] == current["permalink"] == old["url"]
        and reuse["page"]["id"] == current["id"] != old["id"]
        and current["sku"] != old["sku"]
        and reuse["old_id"]["rows"][0]["permalink"] != old["url"],
        "failed to reproduce URL reuse",
    )
    return summary


def observe_one(ask, url):
    """Discover a single candidate using the supplied URL alone."""
    page = read_page(ask, url)
    entry = {"page": page}
    head = page.get("head", {})
    roots = head.get("https://api.w.org/", [])
    if page["status"] != 200 or head.get("canonical") != [url] or len(roots) != 1:
        return entry
    origin = {"root": roots[0]}
    query = {"_fields": "id,link", "slug": unquote(slug_from_url(url))}
    wp = request(ask, origin, WP, query)
    entry["wp"] = wp
    if len(wp.get("rows", [])) == 1 and wp["rows"][0]["link"] == url:
        params = include_from_links([{"url": url}], wp["rows"])
        entry["woo"] = request(ask, origin, ROUTE, params)
    return entry


def measure_single():
    with shop() as ask, ThreadPoolExecutor(max_workers=4) as pool:
        ids = ask("seed", seeds=seeds(0))
        ask("style", style="normal")
        idx = ask("index", ids=ids)
        targets = {key: r["url"] for key, r in idx["rows"].items()} | malformed(
            idx, "normal"
        )
        observed = collect(
            pool, {k: (observe_one, ask, url) for k, url in targets.items()}
        )
        return {"index": idx, "single": observed}


def grade_single(data):
    idx = data["index"]
    targets = idx["rows"]
    check(
        set(data["single"]) == set(SEEDS) | set(malformed(idx, "normal")),
        "singleton coverage",
    )
    ready = 0
    for key, entry in data["single"].items():
        page = entry["page"]
        if key not in targets:
            check("woo" not in entry, "wrong URL followed")
            continue
        fixture = targets[key]
        wp, woo = entry["wp"], entry["woo"]
        check(
            page["url"] == fixture["url"] and wp["slug"] == [unquote(fixture["slug"])],
            "wrong singleton slug",
        )
        check_join([fixture], wp, woo)
        found = matches(page, wp, woo)
        check((found is not None) == bool(fixture["sku"]), "wrong enrollment")
        ready += found is not None
    return {
        "matched": len(targets),
        "ready": ready,
        "controls": len(data["single"]) - len(targets),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument(
        "--single",
        action="store_true",
        help="Inspect one address at a time on a second install",
    )
    args = parser.parse_args()
    path, run, verify = (
        (SINGLE, measure_single, grade_single)
        if args.single
        else (REPORT, measure, grade)
    )
    if args.measure:
        data = run()
        verify(data)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    else:
        print(verify(json.loads(path.read_text())))


if __name__ == "__main__":
    main()
