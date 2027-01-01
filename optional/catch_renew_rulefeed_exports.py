"""Capture and verify native Flycart CSV exports from two disposable stores."""

import csv
import hashlib
import io
import json
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quotepulse_plugin as plug

DATA = plug.ROOT / "results/measured/catch-renew-rulefeed-exports.json"
FIXTURE = Path(__file__).with_suffix(".php")
BASE = 1956528000  # 2032-01-01 00:00 UTC. No simulated change to the server clock.
VERSIONS = ["7.2", "11.4.1", "2.6.18", "8.5.4"]
PIN = "80726137db9860a8e6ebb1698bd0d6e9c27da3200eb9cb3fa388a2252f52d322"
FIELDS = [
    "id",
    "enabled",
    "deleted",
    "exclusive",
    "title",
    "priority",
    "apply_to",
    "filters",
    "conditions",
    "product_adjustments",
    "cart_adjustments",
    "buy_x_get_x_adjustments",
    "buy_x_get_y_adjustments",
    "bulk_adjustments",
    "set_adjustments",
    "other_discounts",
    "date_from",
    "date_to",
    "usage_limits",
    "rule_language",
    "used_limits",
    "additional",
    "max_discount_sum",
    "advanced_discount_message",
    "discount_type",
    "used_coupons",
    "created_by",
    "created_on",
    "modified_by",
    "modified_on",
]


def need(ok):
    if not ok:
        raise ValueError("RuleFeed native export mismatch")


def plan(stage):
    """Rule helper inputs. ID 4 in the small store uses the AJAX route."""
    if stage == "large":
        return [
            [i + 4, False, BASE + i * 3600, False, 2, 5 + i % 11, False]
            for i in range(120)
        ]
    need(stage in ("before", "after"))
    update = stage == "after"
    return [
        [
            n,
            update and n != 14,
            None
            if n == 12
            else BASE + (n - 4) * 3600 + (1800 if update and n == 9 else 0),
            n == 10 or (update and n == 13),
            3 if update and n == 6 else 2,
            15 if update and n == 5 else 10,
            n == 11,
        ]
        for n in ([5, 6, 9, 13, 14] if update else range(5, 14))
    ]


def capture():
    def batch(invoke, stage):
        params = plan(stage)
        need(invoke("batch", params) == [p[0] for p in params])
        return invoke("export")

    with patch.object(plug, "FIXTURE", FIXTURE):
        with plug.shop() as invoke:
            context = invoke("context")
            reply = invoke("save", BASE)
            need(reply["success"] is True and reply["data"]["rule_id"] == 4)
            before = batch(invoke, "before")
            for op, n in [("disable", 7), ("delete", 8)]:
                need(invoke(op, n)[op] == op + "d")
            after = batch(invoke, "after")
        with plug.shop() as invoke:
            need(invoke("context") == context)
            large = batch(invoke, "large")
    return {
        **context,
        "zip": plug.ZIP,
        "fixture": plug.sha(FIXTURE.read_bytes()),
        "before": before,
        "after": after,
        "large": large,
    }


def rows(raw):
    """Require the pinned 30-column export, including blank fields and disabled rows."""
    doc = csv.reader(io.StringIO(raw, newline=""), strict=True)
    need(next(doc, []) == FIELDS)
    result = {}
    for values in doc:
        need(len(values) == len(FIELDS))
        row = dict(zip(FIELDS, values, strict=True))
        key = int(row["id"])
        need(key > 0 and key not in result and str(key) == row["id"])
        need(row["enabled"] in ("0", "1") and row["deleted"] == "0")
        for col in ["created_on", "modified_on"]:
            datetime.strptime(row[col] + "+0900", "%Y-%m-%d %H:%M:%S%z")
        result[key] = row
    return result


def compare_fields(data):
    """Only native creation/modification wall times vary on a fresh run."""
    normal = {}
    for stage in ("before", "after", "large"):
        normal[stage] = [
            [
                value
                for key, value in row.items()
                if key not in ("created_on", "modified_on")
            ]
            for row in rows(data[stage]).values()
        ]
    return normal


def verify(data):
    meta = {
        "product": 10,
        "other": 11,
        "offset": 9 * 3600,
        "zone": "Asia/Seoul",
        "versions": VERSIONS,
        "zip": plug.ZIP,
        "fixture": plug.sha(FIXTURE.read_bytes()),
    }
    need(set(data) == set(meta) | {"before", "after", "large"})
    need(all(data[k] == v for k, v in meta.items()))
    expected = {4: [4, False, BASE, False, 2, 10, False]}
    summary = {}
    for stage in ("before", "after", "large"):
        if stage == "after":
            del expected[8]
        if stage == "large":
            expected = {}
        expected.update({step[0]: step for step in plan(stage)})
        items = rows(data[stage])
        need(list(items) == [1, 2, 3, *expected])
        need(all(int(r["priority"]) == p for p, r in enumerate(items.values(), 1)))
        need(
            [items[n]["discount_type"] for n in (1, 2, 3)]
            == ["wdr_simple_discount", "wdr_bulk_discount", "wdr_cart_discount"]
        )
        need(all(items[n]["enabled"] == "0" for n in (1, 2, 3)))
        for n, (_, _, start, other, qty, pct, condition) in expected.items():
            row = items[n]
            ajax = n == 4 and stage != "large"
            need(row["enabled"] == ("0" if stage == "after" and n == 7 else "1"))
            need(row["discount_type"] == "wdr_bulk_discount")
            need(row["exclusive"] == row["usage_limits"] == "0")
            need(
                row["title"] == ('두 개, "오전" 할인' if ajax else f"Local window {n}")
            )
            need(
                row["product_adjustments"]
                == row["set_adjustments"]
                == ('{"cart_label":""}' if ajax else "[]")
            )
            need(
                row["additional"]
                == ('{"condition_relationship":"and"}' if ajax else "[]")
            )
            local = start + meta["offset"] if start is not None else None
            need(row["date_from"] == (str(local) if local else ""))
            need(row["date_to"] == (str(local + 600) if local else ""))
            cast = str if ajax else int
            need(
                json.loads(row["filters"])
                == [
                    {
                        "type": "products",
                        "method": "in_list",
                        "value": [cast(meta["other"] if other else meta["product"])],
                        "product_variants": [],
                        "product_variants_for_sale_badge": [],
                    }
                ]
            )
            bulk = {
                "operator": "product",
                "ranges": [
                    {
                        "from": cast(qty),
                        "to": cast(qty),
                        "type": "percentage",
                        "value": cast(pct),
                        "label": "",
                    }
                ],
            }
            if ajax:
                bulk["cart_label"] = ""
            need(json.loads(row["bulk_adjustments"]) == bulk)
            cond = [
                {
                    "type": "cart_subtotal",
                    "options": {
                        "operator": "greater_than_or_equal",
                        "value": 350000,
                        "calculate_from": "from_cart",
                    },
                }
            ]
            need(json.loads(row["conditions"]) == (cond if condition else []))
        summary[stage] = {
            "rows": len(items),
            "enabled": sum(r["enabled"] == "1" for r in items.values()),
            "bytes": len(data[stage].encode()),
        }
    before, after = rows(data["before"]), rows(data["after"])
    need(before[4] == after[4] and before[7] | {"enabled": "0"} == after[7])
    return summary


def frozen():
    raw = DATA.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    verify(data)
    return data


def live():
    baseline = frozen()
    data = capture()
    verify(data)
    need(compare_fields(data) == compare_fields(baseline))
    return data


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit(
            "use --live for two disposable local stores or no arguments for the frozen capture"
        )
    sample = live() if sys.argv[1:] else frozen()
    print(json.dumps(verify(sample), sort_keys=True))
