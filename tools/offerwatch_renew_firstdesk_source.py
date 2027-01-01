"""Explicit WooCommerce public source. No account, cookies, cross-origin links or redirects."""

import http.client
import re
from pathlib import Path
from urllib.parse import urlsplit

from . import offerwatch_renew_firstdesk as desk

need = desk.need


def origin(store):
    address = urlsplit(store)
    need(address.scheme == "https" and not address.query and not address.fragment)
    need(address.path in ("", "/") and address.netloc == address.hostname)
    host = address.hostname
    need(type(host) is str and len(host) < 254 and "." in host)
    need(
        all(
            re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", v)
            for v in host.split(".")
        )
    )
    need(re.fullmatch("[a-z]{2,63}", host.split(".")[-1]))
    need(store in ("https://" + host, "https://" + host + "/"))
    return host


def request(host, uri):
    conn = http.client.HTTPSConnection(host, timeout=10)
    try:
        conn.request(
            "GET",
            uri,
            headers={
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "Cache-Control": "no-cache",
                "User-Agent": "OfferWatch-FirstDesk/1",
            },
        )
        with conn.getresponse() as r:
            need(r.status == 200 and r.headers.get_content_type() == "application/json")
            need(r.headers.get("Content-Encoding", "identity") == "identity")
            counts = [r.getheader(k, "") for k in ("X-WP-Total", "X-WP-TotalPages")]
            need(all(re.fullmatch("0|[1-9][0-9]{0,4}", x) for x in counts))
            return int(counts[0]), int(counts[1]), r.read(desk.MAX + 1)
    finally:
        conn.close()


def fetch(store, include=(), get=request):
    """Compare two complete projections across multi-page reads. No claim of atomicity."""
    batch = list(include)
    result = walk(store, batch, get)
    if max(len(result), len(batch)) > 100:
        repeated = walk(store, batch, get)
        need(
            [r["id"] for r in result] == [r["id"] for r in repeated]
            and desk.reduce_items(result) == desk.reduce_items(repeated)
        )
        return repeated
    return result


def walk(store, include, get):
    """Track each selected identity independently even if its page changes."""
    host = origin(store)
    ids = list(include)
    need(len(ids) <= 1000 and len(set(ids)) == len(ids))
    for i in ids:
        desk.number(i, 2**31)
    result = []
    seen = set()
    size = 0
    for subset in (
        [sorted(ids)[i : i + 100] for i in range(0, len(ids), 100)] if ids else [[]]
    ):
        page = 1
        counts = None
        while True:
            path = f"/wp-json/wc/store/v1/products?orderby=id&order=asc&per_page=100&page={page}"
            if subset:
                path += "&include=" + ",".join(map(str, subset))
            n, p, raw = get(host, path)
            need(0 <= n <= 1000 and p == (n + 99) // 100)
            need(not counts or counts == (n, p))
            counts = (n, p)
            rows = desk.native(raw)
            size += len(raw)
            need(size <= desk.MAX_TOTAL and len(rows) == min(100, n - (page - 1) * 100))
            for row in rows:
                i = desk.number(row["id"], 2**31)
                need(i not in seen and (not subset or i in subset))
                if not ids and result:
                    need(i > result[-1]["id"])
                seen.add(i)
                result.append(row)
            if page >= p:
                break
            page += 1
    return result


def read_file(path):
    file = Path(path)
    need(file.is_file() and not file.is_symlink())
    with file.open("rb") as f:
        return desk.native(f.read(desk.MAX + 1))
