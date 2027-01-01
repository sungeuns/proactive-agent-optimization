"""Compare equivalent, visible observations with structured ones and local history."""

import gzip
import re
from copy import deepcopy
from itertools import combinations

from . import catch_renew as r
from . import catch_renew_review as check

w, renew, need, exact = r.w, r.renew, r.need, r.exact
LINE = re.compile(
    r"<p>(WX-10[1-8]) product ([1-9][0-9]*) regular KRW ([1-9][0-9]*) observed UTC ms ([1-9][0-9]*) to ([1-9][0-9]*)</p>\n"
)


def markup(observations):
    return "".join(
        f"<p>{n} product {v['id']} regular KRW {v['unit']} observed UTC ms {v['from_ms']} to {v['to_ms']}</p>\n"
        for n, v in sorted(observations.items())
    ).encode("ascii")


def parse(raw, ids):
    need(type(raw) is bytes and len(raw) <= 4096)
    rows = {}
    for line in raw.decode("ascii").splitlines(keepends=True):
        match = LINE.fullmatch(line)
        need(match)
        sku, code, unit, a, b = match.groups()
        need(sku in ids and sku not in rows)
        p = {"id": int(code), "unit": int(unit), "from_ms": int(a), "to_ms": int(b)}
        renew._proof(p, ids[sku])
        rows[sku] = p
    need(raw == markup(rows))
    return rows


def size(rows):
    body = w.encode(rows).encode()
    return [len(body), len(gzip.compress(body, compresslevel=6, mtime=0))]


def stripped(data):
    result = deepcopy(data)
    for item in result:
        item["extensions"].pop(renew.EXT, None)
    return result


def cost(doc):
    rows = [w.read(row["raw"].encode()) for row in doc["log"]]

    # Re-serialize both arms in the same order, with identical per-request check tokens.
    def add(block):
        return [sum(x) for x in zip(*(size(p) for p in block), strict=True)]

    full = add(rows)
    plain = add([stripped(p) for p in rows])
    past = add([stripped(p) for p in rows[:-2]])
    unshared = add([stripped(p) for p in rows[-2:]])
    enhanced = add(rows[-2:])
    simulated = {}
    for k in (1, 2, 10, 100):
        simulated[k] = {
            "per_agent": [k * b for b in plain],
            "shared": [a + k * b for a, b in zip(past, enhanced, strict=True)],
            "same_host": [a + k * b for a, b in zip(past, unshared, strict=True)],
        }
    return {
        "public": full,
        "plain": plain,
        "past": past,
        "latest": enhanced,
        "clients": simulated,
    }


def compare(doc):
    reads = check.wire(doc)
    ids = doc["ids"]
    first = reads["first"][0]
    price_pages = doc["html"]
    now = first.observed_ms
    opts = r.settings(doc["t"])
    state = None
    for k in ("initial", "middle"):
        if k in reads:
            row = reads[k][0]
            state = renew.observe(
                row,
                store=r.STORE,
                origin_current=True,
                now_ms=row.observed_ms,
                previous=state,
            )
    local = state["regular"]
    body = markup(local)
    published = parse(body, ids)
    prices = {}
    for name, fragment in price_pages.items():
        html = fragment.partition("<script ")[0]
        sale, unit = r.markup.bridge.html_price(html)
        need(sale)
        prices[name] = unit
    selected = sorted(
        n
        for n, p in published.items()
        if p["from_ms"] > opts["watches"][n]["registered_ms"]
        and p["to_ms"] < first.requested_ms
        and p["unit"] > prices[n]
        and prices[n] + 4000 <= opts["watches"][n]["cap"]
    )
    exact(selected, doc["choices"]["regular"])
    actual = w.read(first.raw)
    normalized = stripped(actual)
    for p in normalized:
        if p["sku"] in local:
            p["extensions"][renew.EXT] = local[p["sku"]]
    expected = renew.select(first, now_ms=now, **opts)
    advisory = {k: v for k, v in opts.items() if k not in ("store", "origin_current")}
    exact(
        expected,
        renew.plan(
            approved=ids,
            products=normalized,
            now_ms=now,
            requested_ms=first.requested_ms,
            **advisory,
        ),
    )
    # Every subset of notified names must suppress exactly those observations on a replay.
    names = sorted(expected["check"])
    cases = 0
    for length in range(len(names) + 1):
        for previous in combinations(names, length):
            config = deepcopy(opts)
            for n in previous:
                config["watches"][n]["last_shown_ms"] = first.requested_ms - 1
            choices = renew.select(first, now_ms=now, **config)
            exact(sorted(choices["check"]), sorted(set(names) - set(previous)))
            cases += 1
    return {
        "visible_html": selected,
        "bytes": len(body),
        "subsets": cases,
        "cost": cost(doc),
    }


if __name__ == "__main__":
    for doc in r.pair():
        print(compare(doc))
