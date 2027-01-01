"""Compare native Flycart admin changes, QuotePulse signals and request-bound snapshots."""

import json
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quotepulse_plugin as plug
from . import catch_renew_rulefeed_exports as exp

FIXTURE = Path(__file__).with_suffix(".php")
HOOK = plug.ROOT / "tools/offerwatch_renew_quotepulse_hook.php"
DATA = plug.ROOT / "results/measured/catch-renew-rulerelay-hooks.json"
PIN = "0f50f7e36ec1af6b49985afdc9f5d7ebae426436d07ec24429945bdc9c02cdc8"
T = exp.BASE
PLAN = [
    ("add", "save_rule", [0, T, 10]),
    ("edit", "save_rule", [4, T + 300, 15]),
    ("same_save", "save_rule", [4, T + 300, 15]),
    ("off", "manage_status", [4, 0]),
    ("same_off", "manage_status", [4, 0]),
    ("on", "manage_status", [4, 1]),
    ("second", "save_rule", [0, T + 360, 8]),
    ("third", "save_rule", [0, T + 480, 7]),
    ("reorder", "update_priority_order", [4, 6]),
    ("group_off", "bulk_action", ["disable", [4, 5]]),
    ("group_on", "bulk_action", ["enable", [4, 5]]),
    ("remove", "delete_rule", [5]),
    ("group_remove", "bulk_action", ["delete", [4, 6]]),
    ("outside", "helper", [0, T + 1800, 12]),
]


def need(condition):
    if not condition:
        raise ValueError("RuleRelay hook trace mismatch")


def sources():
    return {
        str(p.relative_to(plug.ROOT)): plug.sha(p.read_bytes())
        for p in [FIXTURE, HOOK, exp.FIXTURE, Path(plug.__file__), Path(exp.__file__)]
    }


def capture():
    steps = []
    with patch.object(plug, "FIXTURE", FIXTURE), plug.shop() as call:
        context = call("context")
        first = call("export")
        for name, method, args in PLAN:
            start = time.monotonic_ns()
            response = call("run", [method, args])
            finish = time.monotonic_ns()
            exported = call("export")
            end = time.monotonic_ns()
            print(name, flush=True)
            need(response["ok"] and response["shutdown"] is not None)
            steps.append(
                {
                    "name": name,
                    **response,
                    "csv": exported,
                    "requestUs": (finish - start) // 1000,
                    "exportUs": (end - finish) // 1000,
                }
            )
    return {
        "zip": plug.ZIP,
        "source": sources(),
        "context": context,
        "initial": first,
        "steps": steps,
    }


def stock(raw):
    """Read back only this store's single-product, two-unit fixture from its next export."""
    by_id = exp.rows(raw)
    need(
        list(by_id)[:3] == [1, 2, 3]
        and all(by_id[i]["enabled"] == "0" for i in [1, 2, 3])
    )
    extracted = []
    for i, r in sorted(by_id.items()):
        if i <= 3:
            continue
        need(r["discount_type"] == "wdr_bulk_discount" and r["conditions"] == "[]")
        need(
            json.loads(r["filters"])
            == [
                {
                    "method": "in_list",
                    "type": "products",
                    "value": ["10"],
                    "product_variants": [],
                    "product_variants_for_sale_badge": [],
                }
            ]
        )
        bulk = json.loads(r["bulk_adjustments"])
        need(bulk["operator"] == "product" and len(bulk["ranges"]) == 1)
        b = bulk["ranges"][0]
        need(b["from"] == b["to"] == "2" and b["type"] == "percentage")
        extracted.append(
            [
                i,
                int(r["enabled"]),
                int(r["priority"]),
                int(r["date_from"]),
                int(r["date_to"]),
                int(b["value"]),
            ]
        )
    return extracted


def expected_states():
    """Independent reservation plan. Priority starts at 4 after the three demo rules."""
    a = T + 32400

    def row(n, priority, offset, pct, enabled=1):
        return [n, enabled, priority, a + offset, a + offset + 600, pct]

    q = row(4, 4, 300, 15)
    off = row(4, 4, 300, 15, 0)
    return [
        [row(4, 4, 0, 10)],
        [q],
        [q],
        [off],
        [off],
        [q],
        [q, row(5, 5, 360, 8)],
        [q, row(5, 5, 360, 8), row(6, 6, 480, 7)],
        *[
            [row(4, 6, 300, 15, on), row(5, 4, 360, 8, on), row(6, 5, 480, 7)]
            for on in (1, 0, 1)
        ],
        [row(4, 5, 300, 15), row(6, 4, 480, 7)],
        [],
        [row(7, 4, 1800, 12)],
    ]


def verify(data):
    need(data["zip"] == plug.ZIP and data["source"] == sources())
    need(
        data["context"]
        == {
            "product": 10,
            "other": 11,
            "offset": 32400,
            "zone": "Asia/Seoul",
            "versions": exp.VERSIONS,
        }
    )
    prev = stock(data["initial"])
    need(prev == [])
    for (name, method, args), step, expected in zip(
        PLAN, data["steps"], expected_states(), strict=True
    ):
        need(step["name"] == name and step["ok"] is True)
        need(
            step["before"] == prev
            and step["shutdown"] == expected == stock(step["csv"])
        )
        prev = expected
        events = step["events"]
        labels = [kind for kind, _ in events]
        times = [us for _, us in events]
        need(all(type(t) is int and t >= 0 for t in times) and times == sorted(times))
        need(
            all(type(step[k]) is int and step[k] > 0 for k in ("requestUs", "exportUs"))
        )
        need(times[-1] <= step["requestUs"] and labels[-2:] == ["shutdown", "sample"])
        need("write_attempt" in labels)
        need(
            set(labels)
            <= {
                "early",
                "updated_option",
                "write_attempt",
                "shutdown",
                "sample",
                "dirty_rule",
                "advanced_woo_discount_rules_after_save_rule",
                "advanced_woo_discount_rules_after_delete_rule",
                "advanced_woo_discount_rules_after_delete_rules",
            }
        )
        need(labels.count("early") == int(method != "helper"))
        if method != "helper":
            need(labels[0] == "early")
        source = None
        if method in ("save_rule", "helper"):
            source = "save_rule"
        if method == "delete_rule":
            source = "delete_rule"
        if method == "bulk_action" and args[0] == "delete":
            source = "delete_rules"
        native = [k for k in labels if k.startswith("advanced_")]
        need(labels.count("dirty_rule") == int(source is not None))
        need(
            native
            == (
                []
                if source is None
                else ["advanced_woo_discount_rules_after_" + source]
            )
        )
        if source:
            need(
                labels.index("write_attempt")
                < labels.index(native[0])
                < labels.index("dirty_rule")
                < labels.index("shutdown")
            )
    return data


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return verify(json.loads(raw))


def report(data):
    """Count actual changes separately from incidental refreshes and stale retained state."""
    verify(data)
    steps = data["steps"]
    changed = {s["name"] for s in steps if s["before"] != s["shutdown"]}
    strategies = {}
    for mode in (
        "dirty_rule",
        "early",
        "late",
        "updated_option",
        "save_post_product",
        "combined",
    ):
        seen = []
        stale = []
        extra = []
        prev = []
        for step in steps:
            labels = dict(step["events"])
            name = step["name"]
            triggered = (
                mode in labels
                if mode != "combined"
                else ("early" in labels or "dirty_rule" in labels)
            )
            if triggered:
                seen.append(name)
                prev = step["shutdown"]
                if name not in changed:
                    extra.append(name)
            if prev != step["shutdown"]:
                stale.append(name)
        strategies[mode] = {
            "probes": len(seen),
            "hits": len(changed.intersection(seen)),
            "missed": [
                s["name"]
                for s in steps
                if s["name"] in changed and s["name"] not in seen
            ],
            "extra": extra,
            "stale_after": stale,
        }

    def bounds(times):
        return [min(times), statistics.median(times), max(times)]

    marks = [dict(s["events"]) for s in steps]
    return {
        "operations": len(steps),
        "changed": len(changed),
        "trigger": strategies,
        "us": {
            "dispatch_to_shutdown": bounds([e["shutdown"] for e in marks]),
            "read_at_shutdown": bounds([e["sample"] - e["shutdown"] for e in marks]),
            "request_cli": bounds([s["requestUs"] for s in steps]),
            "export_cli": bounds([s["exportUs"] for s in steps]),
        },
    }


def live():
    prior = report(frozen())
    measured = report(capture())
    need(prior["trigger"] == measured["trigger"])
    return measured


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit(
            "use no arguments to verify the archive or --live for a disposable store"
        )
    print(json.dumps(live() if sys.argv[1:] else report(frozen()), sort_keys=True))
