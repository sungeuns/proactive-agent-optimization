"""Offline replay of actual WooCommerce guest pages and Store API observations."""

import re
from pathlib import Path

from tools import offerwatch_renew_firstbadge as fmt

from . import catch_renew_firstbadge_capture as cap
from . import catch_renew_firstbadge_extract as reader
from .catch_renew_firstbadge_capture import need, same

PIN = "689cc508b1972a1f25b74713ad396720e4e18f1b6a266b8721dc5761277350a0"
REPORT = cap.ROOT / "results/catch-renew-firstbadge.json"
START = 105000
LIMIT = 110000
MIDS = {"again": 120000, "same": 104000}
ROLLED = [106000, 103000, 109000, 119000, 105000]


def validate_view(item, markup, row, price):
    """Check recorded flags with the public parser and the separately observed price."""
    store = row["store"] if row else "demo"
    structured = bool(markup and "data-ow-history" in markup)
    same(item["paragraph"], markup)
    if structured:
        same(fmt.read(markup, store, "OW-D", row["prices"][-1]), row)
    try:
        actual = fmt.read(markup or "", store, "OW-D", price)
    except ValueError:
        actual = None
    same(actual, row if structured and row["prices"][-1] == price else None)
    same(
        item,
        {
            "paragraph": markup,
            "label": bool(markup),
            "structured": structured,
            "matchesCurrent": bool(actual),
        },
    )
    return actual


def compare_reader(page, observed, row):
    same([observed["source"], observed["bytes"]], [page["sha256"], page["bytes"]])
    dom = observed["dom"]
    same(len(dom["lines"]), int(page["label"]))
    same(len(dom["nodes"]), int(page["structured"]))
    if page["label"]:
        need(dom["lines"][0].endswith(fmt.label(row)))
    if page["structured"]:
        raw, visible = dom["nodes"][0]
        same(fmt.decode(raw), row)
        same(visible, fmt.label(row))


def validate_snapshot(
    s, price, markup, row, *, short=None, description=None, extension=None, stock=True
):
    page = dict(s["page"])
    need(re.fullmatch(r"[0-9a-f]{64}", page.pop("sha256")))
    need(fmt.positive(page.pop("bytes")))
    same({k: page.pop(k) for k in cap.TEMPLATE}, cap.TEMPLATE)
    same([page.pop("price"), page.pop("displayPrice")], [price, price])
    actual = validate_view(page, markup, row, price)
    api = dict(s["api"])
    api_short = validate_view(api.pop("short"), short, row, price)
    api_long = validate_view(api.pop("description"), description, row, price)
    same(
        api, {"price": price, "currency": "KRW", "stock": stock, "extension": extension}
    )
    return actual, api_short or api_long


def decision(row):
    return fmt.status(row, 1, LIMIT) if row else "hold"


def metadata(data, zone):
    same(
        {k: data[k] for k in ("versions", "theme", "seedPrice")},
        {
            "versions": cap.VERSIONS | {"timezone": zone},
            "theme": "ipsum",
            "seedPrice": START,
        },
    )


def manual(data, refs):
    metadata(data, "Asia/Seoul")
    result = {}
    for name, s in zip(cap.MANUAL, data["steps"], strict=True):
        need(set(s) == {"name", "writePrice", "savedShort", "savedLong", "page", "api"})
        price = 135000 if name == "stale" else START
        same([s["name"], s["writePrice"]], [name, price])
        row = (
            fmt.record(
                "demo",
                "OW-D",
                1,
                [START, MIDS["again" if name == "again" else "same"], START],
            )
            if name != "plain"
            else None
        )
        short = name in ("again", "same", "filtered")
        body = name in ("body", "stale")
        raw = fmt.badge(row) if row else None
        safe = cap.escaped(row) if row else None
        validate_view(
            s["savedShort"],
            (safe if name == "filtered" else raw) if short else None,
            row,
            price,
        )
        validate_view(s["savedLong"], raw if body else None, row, price)
        visible = cap.excerpt(row) if short else raw
        page, api = validate_snapshot(
            s,
            price,
            visible,
            row,
            short=safe if short else None,
            description=safe if body else None,
        )
        compare_reader(s["page"], refs.pop("native/" + name), row)
        result[name] = {
            "price": price,
            "storedAttribute": s["savedShort"]["structured"]
            or s["savedLong"]["structured"],
            "apiAttribute": s["api"]["short"]["structured"]
            or s["api"]["description"]["structured"],
            "pageAttribute": s["page"]["structured"],
            "pageLabel": s["page"]["label"],
            "pageDecision": decision(page),
            "apiDecision": decision(api),
        }
    return result


def automatic(data, zone, state, refs, stores):
    metadata(data, zone)
    actions = iter(data["actions"])
    rows = {}
    watched = None
    cursor_store = None

    def step():
        s = next(actions, None)
        need(type(s) is dict)
        return s

    def event(kind, **fields):
        same(step(), {"action": kind, **fields})

    def edit(value):
        event("edit", state=value, saved=value == "enable", price=START)

    def read(name, prices=None, *, reset=False, first=1, price=START, stock=True):
        nonlocal watched, cursor_store
        s = step()
        need(set(s) == {"action", "name", "page", "api"})
        same([s["action"], s["name"]], ["read", name])
        if reset:
            # An identifier is observable only after consent. It cannot be reused.
            watched = cap.public(s["api"]["extension"])["store"]
            need(watched.startswith("fb-") and watched not in stores)
            stores.add(watched)
            if cursor_store is None:
                cursor_store = watched
        row = fmt.record(watched, "OW-D", first, prices) if prices else None
        actual, _ = validate_snapshot(
            s,
            price,
            cap.escaped(row) if row else None,
            row,
            extension=row or [],
            stock=stock,
        )
        same(actual, row)
        if name in ("before", state, "summary", "rolled", "disabled", "override"):
            key = state + "/" + ("body" if name == state else name)
            compare_reader(s["page"], refs.pop(key), row)
        # The device cursor belongs only to the initial consent interval.
        scoped = actual and actual["store"] == cursor_store
        rows[name] = {
            "price": price,
            "stock": stock,
            "published": bool(actual),
            "first": actual["first"] if actual else None,
            "last": actual["last"] if actual else None,
            "prices": actual["prices"] if actual else [],
            "decision": decision(actual) if scoped else "hold",
            "witnessed": fmt.witnessed(actual, 1, LIMIT) if scoped else "hold",
        }

    event("activate", active=True)
    event("form", label=True, hasCheckField=True, checked=False)
    read("before")
    for value in ("bad", "guest", "enable"):
        edit(value)
    event("form", label=True, hasCheckField=True, checked=True)
    read("first", [START], reset=True)
    path = [START, MIDS[state], START]
    for price in path[1:]:
        event("price", price=price)
    read(state, path)
    read("summary", path)
    read("override", price=135000)
    event("price", price=START)
    read("repeat", path)
    for price in ROLLED:
        event("price", price=price)
    read("rolled", ROLLED, first=4)
    event("second", published=False)
    event("stock", available=False)
    read("unavailable", stock=False)
    event("stock", available=True)
    read("restored", ROLLED, first=4)
    edit("disable")
    read("disabled")
    edit("enable")
    read("reenabled", [START], reset=True)
    event("private", status=404, saved=False)
    read("public_again")
    edit("enable")
    read("before_reset", [START], reset=True)
    event("deactivate", active=False)
    event("activate", active=True)
    read("after_reset")
    need(not list(actions))
    return {"timezone": zone, "actions": len(data["actions"]), "reads": rows}


def verify(doc):
    need(set(doc) == {"sources", "inputSHA256", "manual", "automatic"})
    same(doc["sources"], cap.sources())
    same(sorted(doc["inputSHA256"]), ["automatic", "manual"])
    for key in doc["inputSHA256"].values():
        need(re.fullmatch(r"[0-9a-f]{64}", key))
    base = reader.frozen(reader.FROZEN, reader.PIN)
    plugin = reader.frozen(reader.AUTO, reader.AUTO_PIN)
    refs = {p["name"]: p for p in base["pages"] if p["name"].startswith("native/")}
    refs.update(
        {
            p["name"]: p
            for p in plugin["pages"]
            if p["name"].split("/")[1] in reader.plugin.CASES
        }
    )
    cross = len(refs)
    one = manual(doc["manual"], refs)
    stores = set()
    shops = [
        automatic(shop, zone, state, refs, stores)
        for shop, zone, state in zip(
            doc["automatic"], ("Asia/Seoul", "UTC"), ("again", "same"), strict=True
        )
    ]
    need(not refs and cross == 18 and len(stores) == 6)
    reads = [r for shop in shops for r in shop["reads"].values()]
    published = sum(r["published"] for r in reads)
    return {
        "captureSHA256": PIN,
        "readerSHA256": [reader.PIN, reader.AUTO_PIN],
        "verifierSHA256": cap.digest(Path(__file__).read_bytes()),
        "versions": cap.VERSIONS,
        "theme": cap.TEMPLATE,
        "cursor": 1,
        "limit": LIMIT,
        "totals": {
            "manualPages": len(one),
            "automaticPages": len(reads),
            "automaticActions": sum(shop["actions"] for shop in shops),
            "publishedPageAndAPI": published,
            "withheldPageAndAPI": len(reads) - published,
            "distinctPermissions": len(stores),
            "readerCrossChecks": cross,
        },
        "manual": one,
        "automatic": shops,
    }


def replay():
    return verify(reader.frozen(cap.FROZEN, PIN))


def check():
    result = replay()
    same(result, fmt.decode(REPORT.read_bytes()))
    return result


if __name__ == "__main__":
    t = check()["totals"]
    print(
        f"Verified {t['manualPages']} manual and {t['automaticPages']} automatic WooCommerce guest pages with Store API and {t['readerCrossChecks']} reader matches."
    )
