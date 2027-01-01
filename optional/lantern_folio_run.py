"""Concurrent catalog changes and six alert strategies in one disposable WooCommerce."""

import json
import re
import sys
import tempfile
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tools import lantern_folio as feed

from . import lantern_rollcall_run as single
from .lantern_rollcall_run import (
    ACTIVE,
    ALL,
    base,
    build,
    calibrate,
    host,
    lab,
    need,
    now,
    pid,
    recorded,
    show,
    wait,
    window,
    wire,
)

MODES = ("html", "api", "overlap", "frozen", "block", "direct")
PAIRS = [
    (100, 99),
    (99, 100),
    (104, 98),
    (100, 99),
    (60, 60),
    (99, 99),
    (100, 100),
    (118, 118),
    (99, 100),
    (80, 101),
    (95, 116),
    (100, 110),
    (85, 79),
    (118, 104),
    (100, 99),
    (101, 99),
    (105, 99),
    (109, 98),
    (110, 95),
    (115, 98),
    (118, 96),
    (100, 80),
    (102, 79),
    (105, 78),
    (110, 75),
    (118, 70),
]
WATCH = {pid(s): s for s in ACTIVE}
CATALOG = list(ALL) + [f"{x}{i:03d}" for x in "AZ" for i in range(1, 121)]
PHP = base.ROOT / "optional/lantern_folio_buddy.php"
ROUTE = single.ROUTE.replace("rollcall", "folio")
MIME = single.MIME
DURATION = 7000


def sources():
    return single.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-folio-plan.ko.md",
            "tools/lantern_folio.py",
            "optional/lantern_folio_run.py",
            "optional/lantern_folio_buddy.php",
            "optional/lantern_folio.php",
        )
    }


def render(rows):
    feed.items(rows, 100)
    return (
        "<h1>할인 중인 상품</h1><ul>"
        + "".join(f'<li><a href="/?p={r["id"]}">{r["sku"]}</a></li>' for r in rows)
        + "</ul>"
    ).encode()


def parse(raw):
    matches = re.findall(
        r'<li><a href="/\?p=([0-9]+)">([A-Z0-9]+)</a></li>', raw.decode()
    )
    rows = [{"id": int(n), "sku": sku, "on_sale": True} for n, sku in matches]
    need(render(rows) == raw)
    return rows


def decide(source, mode, stamp, at, fetch):
    proofs = []

    def tx(kind, raw, path):
        body, proof = fetch(kind, raw)
        proofs.append({**proof, "target": path})
        return body

    def rest(key):
        obj = source[key]
        raw = feed.encode(obj["rows"])
        need(len(raw) == obj["body"])
        return tx("json", raw, obj["path"])

    if mode == "frozen":
        pages = feed.generate(
            "demo",
            stamp,
            source["one"]["rows"] + source["fixed"]["rows"],
            approved=True,
        )
        version = feed.read(pages[0])["version"]
        payload = [
            tx("json", b, "/offers/current" if i == 0 else f"/offers/{version}/{i + 1}")
            for i, b in enumerate(pages)
        ]
        rows = feed.collect(payload, shop="demo", now=at, age=DURATION)
    elif mode == "html":
        rows = []
        for i, k in enumerate(("one", "two"), 1):
            rows.extend(parse(tx("html", render(source[k]["rows"]), f"/sale?page={i}")))
    elif mode in ("api", "overlap"):
        rows = feed.array(rest("one")) + feed.array(
            rest("two" if mode == "api" else "overlap")
        )
    else:
        need(mode in ("block", "direct"))
        obj = source[mode]
        (group,) = feed.requests_for(WATCH, blocks=mode == "block")
        need(
            parse_qs(urlsplit(obj["path"]).query)["include"]
            == [",".join(map(str, group))]
        )
        return feed.bound(
            rest(mode), group, WATCH, total=obj["total"], pages=obj["pages"]
        ), proofs
    return feed.matching(rows, WATCH), proofs


def trial(ask, buddy, screens, pool, index, case):
    data = {"case": case, "reads": [], "stages": []}
    jobs = []

    def event(s, job=None, start=None):
        return recorded(ask, "folio", id=pid(s), op="time", job=job, start=start)

    def cart(s):
        return recorded(ask, "lead_woo", op="cart", id=pid(s))

    def check(mode, s, row, period):
        row["cart"] = cart(s)
        at = row["decision"] = now()
        need(period)
        if host.eligible(
            row["cart"][1] | {"quantity": 1},
            s,
            row["db"]["price"],
            100000,
            now=at,
            start=period[0],
            end=period[1],
            allowed=s in ACTIVE,
            notified=row["db"]["notified"],
        ):
            row["screen"] = show(screens[mode], s, period[1])

    def scan(t, requests):
        want = sorted({s for group in requests.values() for s in group})
        pages = recorded(ask, "pages", ids=[pid(s) for s in want])
        need([p["sku"] for p in pages[1]] == want)
        table = {p["sku"]: p for p in pages[1]}
        rows = []
        data["reads"].append({"t": t, "pages": pages, "users": rows})
        order = MODES[t % 6 :] + MODES[: t % 6]
        # One price read per account per round before a second one for any policy.
        for turn in range(max(map(len, requests.values()))):
            for k in order:
                if turn >= len(requests[k]):
                    continue
                sku = requests[k][turn]
                key = k + "-" + sku
                body, proof = wire.fetch("product", build(table[sku]))
                reply = lab.exchange(buddy, [key, body.decode()])
                need(reply["key"] == key)
                row = {"db": reply, "wire": proof}
                rows.append(row)
                if reply["notified"]:
                    jobs.append(pool.submit(check, k, sku, row, window(table[sku])))

    scan(-1, {k: ALL for k in MODES})
    data["revoked"] = now()
    for t, ((left, right), s) in enumerate(zip(PAIRS, ALL, strict=True)):
        stage = {"t": t, "branch": s, "receipts": {}}
        data["stages"].append(stage)
        sale = t >= 2
        background = 179 if sale else 180
        stage["prepare"] = recorded(
            ask, "folio", op="set", id=pid(s), left=left, right=background - left
        )
        at = stage["epoch"] = (now() // 1000 + 2) * 1000
        if sale:
            stage["scheduled"] = event(s, start=at // 1000)
        need(now() < at)
        wait(at)
        if sale:
            stage["start"] = event(s, "start")
        stage["catalog"] = recorded(
            ask, "folio", op="read", id=pid(s), left=right, right=background - right
        )
        stage["control"] = cart(s)
        requests = {}
        for mode in MODES:
            begin = now()
            picks, proofs = decide(stage["catalog"][1], mode, at, begin, wire.fetch)
            requests[mode] = picks
            stage["receipts"][mode] = [begin, proofs, now()]
        scan(t, requests)
        elapsed = now() - at
        wait(at + DURATION)
        if sale:
            stage["end"] = event(s, "end")
        wait(at + DURATION + 1100)
        stage["after"] = cart(s)
        for job in jobs:
            job.result(timeout=3)
        jobs.clear()
        print(t, s, elapsed, [k for k in MODES if requests[k]], flush=True)
        if case == "smoke" and t == 2:
            break
    return data


def run(smoke=False):
    signature = sources()
    panels = {
        key + name: ("OfferWatch  /  " + key, "배송비 포함  " + cost + "원")
        for key in ALL
        for name, cost in (("exact", "100,000"), ("wrong", "100,001"))
    }
    db = lab.runtime.database

    @contextmanager
    def temp_tables(dest, location, exe, env):
        with (
            tempfile.TemporaryDirectory(
                dir=base.ROOT / "artifacts", prefix="folio-tmp-"
            ) as d,
            db(dest, location, exe, dict(env, TMPDIR=d)) as password,
        ):
            yield password

    with (
        patch.object(lab.runtime, "database", temp_tables),
        patch.object(base, "PHP", PHP),
        patch.object(base, "ROUTE", ""),
        patch.object(base.woo, "ROLE", ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", dict.fromkeys(CATALOG, 111000)),
        patch.object(base, "SKU", ALL[1]),
        patch.object(base, "MODES", MODES),
        patch.object(base, "CASES", {"smoke" if smoke else "folio": None}),
        patch.object(base, "trial", trial),
        patch.dict(wire.MIME, MIME),
        patch.object(base.display.Screen, "calibrate", calibrate),
        patch.dict(base.display.PANEL, panels),
    ):
        doc = base.run()
    need(signature == sources())
    return dict(doc, writer="folio", sources=signature)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-folio-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name)
