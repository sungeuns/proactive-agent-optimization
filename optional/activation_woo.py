"""Clocked WooCommerce sale transitions. Read archived observations by default."""

import argparse
import json
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from tools.sale_card import render

from .store_return import check, utc
from .woo import runtime

NAMES = {
    "idle": "P-PLAIN",
    "soon": "P-MICRO",
    "late": "P-BOTH",
    "cancel": "P-JSONLD",
    "move": "P-LABELS",
}
SKUS = list(NAMES.values())
DURATION = 76
SHIFT = 24
FILES = {
    zone: runtime.ROOT / f"results/activation-woo-{zone.split('/')[-1].lower()}.json"
    for zone in ("UTC", "Asia/Seoul")
}
FILES["include"] = runtime.ROOT / "results/activation-woo-include.json"
WAVES = {
    "before": -7,
    "start": 1.1,
    "soon": 7,
    "late": 18,
    "moved": 25,
    "active": 67,
    "expired": 77.1,
    "soon_end": 83,
    "late_end": 94,
    "all_done": 101,
}
JOBS = {
    6: ("soon", "start"),
    17: ("late", "start"),
    82: ("soon", "end"),
    93: ("late", "end"),
}
PULSES = [-0.78, 0.01, 75.22, 76.01]


@contextmanager
def shop(zone):
    original = runtime.HERE
    entry = (original / "bootstrap.php").read_text()
    flag = "if ($role==='store_return')"
    check(entry.count(flag) == 1, "missing injection site")
    role = "if ($role==='activation') {require __DIR__.'/../activation_woo.php'; ow_reply(aw_run($input));}\n"
    quoted = str(original).replace("\\", "\\\\").replace("'", "\\'")
    code = entry.replace(flag, role + flag).replace("__DIR__", "'" + quoted + "'")
    with tempfile.TemporaryDirectory(prefix="ow-activation-", dir="/tmp") as tmp:
        root = Path(tmp)
        (root / "bootstrap.php").write_text(code)
        with (
            patch.object(runtime, "HERE", root),
            runtime.store(zone=zone, bytecode=True) as ask,
        ):
            yield ask


def item(sku, t):
    if not t:
        return {
            "sale_price": "",
            "date_on_sale_from_gmt": None,
            "date_on_sale_to_gmt": None,
        }
    a, b = utc(t), utc(t + DURATION)
    fields = {
        "sku": sku,
        "identifier": "lamp-dec",
        "price": "97000",
        "priceCurrency": "KRW",
        "validFrom": a,
        "validThrough": b,
    }
    return {
        "description": render(fields, "cue"),
        "sale_price": "97000",
        "date_on_sale_from_gmt": a[:-1],
        "date_on_sale_to_gmt": b[:-1],
    }


def page(raw, sku):
    html = raw["html"]
    head, tail = html.split('<p class="wp-block-post-excerpt__excerpt">', 1)
    prices = re.findall(r"<bdi>([0-9,]+)<", head)
    (long,) = re.findall(
        r"<h2[^>]*>\s*Description\s*</h2>\s*(.*?)\s*</div>", tail, re.DOTALL
    )
    (product,) = [
        rec
        for script in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL
        )
        for rec in json.loads(script).get("@graph", [])
        if rec.get("@type") == "Product" and rec.get("sku") == sku
    ]
    (offer,) = product["offers"]
    check(
        product["url"] == raw["url"] and offer["priceCurrency"] == "KRW", "wrong page"
    )
    return {
        "price": int(prices[-1].replace(",", "")),
        "schema": int(offer["price"]),
        "bounds": [offer.get(k) for k in ("validFrom", "validThrough")],
        "description": long,
    }


def now():
    return time.time_ns() // 1000000


def measure(variant):
    grouped = variant == "include"
    zone = "Asia/Seoul" if grouped else variant
    with shop(zone) as ask, ThreadPoolExecutor(max_workers=4) as pool:
        ids = ask(
            "seed",
            items=[{"sku": sku, "price": 150000} for sku in SKUS],
            threshold=90000,
        )["ids"]
        setup = ask("store_return", op="setup")
        check(setup["control"]["status"] == 403, "contributor must be denied")
        versions = ask("versions")

        def probe(op, **kwargs):
            return ask("activation", op=op, **kwargs)

        def back():
            return dict(zip(SKUS, probe("back", skus=SKUS), strict=True))

        def put(items):
            write = probe("put", items=items)
            return {"write": write, "back": back(), "at": now()}

        start = int(time.time()) + 13
        initial = put({sku: item(sku, start) for sku in SKUS})
        changed = put(
            {
                NAMES["cancel"]: {
                    "sale_price": "",
                    "date_on_sale_from_gmt": "",
                    "date_on_sale_to_gmt": "",
                }
                if grouped
                else item(NAMES["cancel"], None),
                NAMES["move"]: item(NAMES["move"], start + SHIFT),
            }
        )
        print(
            zone, initial["back"][SKUS[0]], changed["back"][NAMES["cancel"]], flush=True
        )
        waves = {}
        jobs = []
        pulses = []

        def wave():
            begin = now()
            cards = {
                sku: pool.submit(ask, "store_return", op="page", sku=sku)
                for sku in SKUS
            }
            baskets = {sku: pool.submit(ask, "rest", id=ids[sku]) for sku in SKUS}
            lists = pool.submit(
                probe, "list", skus=SKUS, ids=[ids[k] for k in SKUS] if grouped else []
            )
            guest = pool.submit(probe, "guest", skus=SKUS)
            backend = pool.submit(back)
            public = {sku: page(c.result(), sku) for sku, c in cards.items()}
            carts = {sku: b.result() for sku, b in baskets.items()}
            row = {
                "begin": begin,
                "public": public,
                "carts": carts,
                "lists": lists.result(),
                "guest": dict(zip(SKUS, guest.result(), strict=True)),
                "back": backend.result(),
                "finish": now(),
            }
            print(
                zone,
                round(begin / 1000 - start, 2),
                row["finish"] - begin,
                row["lists"]["sale"],
                flush=True,
            )
            return row

        times = {t: k for k, t in WAVES.items()}
        for t in sorted([*times, *JOBS, *PULSES]):
            time.sleep(max(0, start + t - time.time()))
            if t in JOBS:
                name, edge = JOBS[t]
                jobs.append(probe("job", sku=NAMES[name], edge=edge))
            elif t in PULSES:
                pulses.append(probe("pulse"))
            else:
                waves[times[t]] = wave()
        return {
            "versions": versions,
            "start": start,
            "initial": initial,
            "changed": changed,
            "jobs": jobs,
            "pulses": pulses,
            "waves": waves,
            "orders": ask("orders")["count"],
        }


def verify_cart(cart, sku):
    check(
        cart
        == {
            "status": "ready",
            "sku": sku,
            "currency": "KRW",
            "decimals": 0,
            "count": 1,
            "coupon_applied": False,
            "shipping": 0,
            "discount": 0,
            "tax": 0,
            "total": cart["total"],
        },
        "guest cart context changed",
    )
    return cart["total"]


def verify_write(block, ids, start, changed, grouped):
    write = block["write"]
    check(
        write["identity"]
        == {"roles": ["shop_manager"], "unfiltered": False, "filter": True},
        "manager role",
    )
    check(set(write["out"]) == set(SKUS[3:] if changed else SKUS), "missing edit")
    for name, sku in NAMES.items():
        row = block["back"][sku]
        a = start + (SHIFT if name == "move" and changed else 0)
        b = a + DURATION
        cancel = changed and name == "cancel"
        cleared = grouped and cancel
        expected_sale = "" if cancel else "97000"
        check(row["id"] == ids[sku] and row["sale"] == expected_sale, "saved sale")
        check(
            row["from"] == (None if cleared else utc(a)[:-1])
            and row["to"] == (None if cleared else utc(b)[:-1]),
            "saved schedule",
        )
        check(
            row["stored"] == row["view"] == row["edit"] == row["admin"] == 150000
            and row["index"] == [150000, False],
            "pre-sale price",
        )
        expected = {} if cleared else {"start": a, "end": b}
        check(
            {k: v[1] for k, v in row["pending"].items()} == expected,
            "schedule mismatch",
        )
        if sku in write["out"]:
            check(
                write["out"][sku]
                == {
                    "status": 200,
                    "can_edit": True,
                    "sale": expected_sale,
                    "end_gmt": row["to"],
                },
                "write rejected",
            )


def verify_lists(lists, ids, grouped):
    check(set(lists["all"]) == set(ids), "incomplete base listing")
    for arm, filters in [
        ("all", {}),
        ("sale", {"on_sale": "true"}),
        ("budget", {"max_price": 98000}),
    ]:
        found = lists[arm]
        check(all(lists["all"].get(s) == v for s, v in found.items()), "list row drift")
        if grouped:
            base = {
                "per_page": len(ids),
                **{f"include[{i}]": ids[s] for i, s in enumerate(SKUS)},
            }
            check(
                lists["query"][arm] == urlencode(base | filters),
                "different product group",
            )
            check(
                sorted(lists["found"][arm]) == sorted(ids[s] for s in found),
                "unexpected list IDs",
            )


def grade(data, variant):
    """Verify the saved observations before scoring one first qualifying sample per SKU."""
    grouped = variant == "include"
    check(
        variant in FILES
        and data["versions"]["timezone"] == ("Asia/Seoul" if grouped else variant)
        and data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
        and data["orders"] == 0,
        "wrong store",
    )
    t = data["start"]
    changed = data["changed"]
    ids = {sku: data["initial"]["back"][sku]["id"] for sku in SKUS}
    check(len(set(ids.values())) == len(SKUS), "duplicate ID")
    check(
        data["initial"]["at"] < changed["at"] < data["waves"]["before"]["begin"],
        "edits after first sample",
    )
    verify_write(data["initial"], ids, t, False, grouped)
    verify_write(changed, ids, t, True, grouped)
    for sku in (NAMES["cancel"], NAMES["move"]):
        prior = data["initial"]["back"][sku]["pending"]
        replacement = changed["back"][sku]["pending"]
        if sku == NAMES["cancel"]:
            check(replacement == ({} if grouped else prior), "wrong cancellation jobs")
        else:
            check(
                all(v[0] != prior[k][0] for k, v in replacement.items()),
                "old job still queued after date move",
            )
    intervals = []
    for event, (offset, (name, edge)) in zip(data["jobs"], JOBS.items(), strict=True):
        sku = NAMES[name]
        job, due = changed["back"][sku]["pending"][edge]
        check(
            event["sku"] == sku
            and event["edge"] == edge
            and event["job"] == job
            and event["due"] == due
            and event["status"] == "complete",
            "unverified action",
        )
        check(
            len(event["events"]) == 1
            and due * 1000 <= event["begin"] <= event["events"][0] <= event["finish"],
            "early or repeated action",
        )
        intervals.append((offset, event["begin"], event["finish"]))
    for pulse, offset in zip(data["pulses"], PULSES, strict=True):
        begin, end = pulse["begin"], pulse["finish"]
        intervals.append((offset, begin, end))
        check(begin // 1000 == end // 1000 == int(t + offset), "missed boundary second")
        active = t <= begin // 1000 <= t + DURATION
        sku = NAMES["idle"]
        guest = pulse["row"]
        check(
            guest["id"] == ids[sku]
            and guest["description"] == item(sku, t)["description"]
            and guest["active"] is active,
            "bad boundary listing",
        )
        check(
            guest["price"]
            == verify_cart(pulse["cart"], sku)
            == (97000 if active else 150000),
            "bad boundary cart",
        )
    check(set(data["waves"]) == set(WAVES), "missing wave")
    first = {k: {} for k in ("all", "sale", "budget")}
    stale = {k: 0 for k in first}
    hidden = {k: 0 for k in first}
    checks = {}
    for key, offset in WAVES.items():
        wave = data["waves"][key]
        begin, end = wave["begin"], wave["finish"]
        intervals.append((offset, begin, end))
        lists = wave["lists"]
        verify_lists(lists, ids, grouped)
        valid = set()
        for name, sku in NAMES.items():
            a = t + (SHIFT if name == "move" else 0)
            b = a + DURATION
            check(
                end < a * 1000
                or a * 1000 <= begin <= end < b * 1000
                or begin >= (b + 1) * 1000,
                "sample straddles transition",
            )
            active = name != "cancel" and a * 1000 <= begin and end < b * 1000
            label = item(sku, a)["description"]
            guest, public, back = (wave[k][sku] for k in ("guest", "public", "back"))
            check(
                guest["id"] == back["id"] == ids[sku]
                and public["description"] == guest["description"] == label,
                "description or id drift",
            )
            expected = [a, b] if active else [None, None]
            check(
                [
                    datetime.fromisoformat(x).timestamp() if x else None
                    for x in public["bounds"]
                ]
                == expected,
                "wrong Offer window",
            )
            total = verify_cart(wave["carts"][sku], sku)
            check(
                total
                == guest["price"]
                == public["price"]
                == public["schema"]
                == back["view"]
                == back["admin"]
                == (97000 if active else 150000),
                "guest and backend disagreement",
            )
            check(
                guest["active"] is active and lists["all"][sku] == [total, active],
                "list content disagrees",
            )
            original = changed["back"][sku]
            pending = original["pending"].copy()
            for event in data["jobs"]:
                if event["sku"] == sku and event["finish"] < begin:
                    del pending[event["edge"]]
            indexed = "start" not in pending and "end" in pending
            check(
                back["pending"] == pending
                and back["sale"] == original["sale"]
                and back["from"] == original["from"]
                and back["to"] == original["to"],
                "unexpected scheduler activity",
            )
            check(
                back["stored"] == back["edit"] == (97000 if indexed else 150000)
                and back["index"] == [back["stored"], indexed],
                "persisted price drift",
            )
            if total <= 98000:
                valid.add(sku)
                for arm, leads in first.items():
                    if sku in lists[arm]:
                        leads.setdefault(sku, b * 1000 - end)
        checks[key] = {}
        for arm in first:
            seen = set(lists[arm])
            hidden[arm] += len(valid - seen)
            stale[arm] += len(seen - valid)
            checks[key][arm] = [len(valid), len(valid & seen), len(seen - valid)]
    last = changed["at"]
    for offset, begin, end in sorted(intervals):
        check(last < begin <= end, "overlap or out of order")
        check(0 <= begin - round((t + offset) * 1000) < 1000, "missed observation slot")
        last = end
    counts = {
        arm: [sum(row[arm][i] for row in checks.values()) for i in range(3)]
        for arm in first
    }
    return {
        "valid_rows": counts["all"][0],
        "matched_rows": {arm: stats[1] for arm, stats in counts.items()},
        "first_matches": {k: len(rows) for k, rows in first.items()},
        "lead_ms": first,
        "over_60s": {
            k: sum(m > 60000 for m in rows.values()) for k, rows in first.items()
        },
        "checks": checks,
        "hidden": hidden,
        "over_limit": stale,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", choices=FILES)
    parser.add_argument(
        "--details",
        action="store_true",
        help="Print per-SKU lead times and per-wave [valid, matching, over-limit] counts",
    )
    args = parser.parse_args()
    if args.measure:
        data = measure(args.measure)
        grade(data, args.measure)
        FILES[args.measure].write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )
    else:
        for zone, path in FILES.items():
            result = grade(json.loads(path.read_text()), zone)
            if not args.details:
                del result["checks"], result["lead_ms"]
            print(zone, json.dumps(result))


if __name__ == "__main__":
    main()
