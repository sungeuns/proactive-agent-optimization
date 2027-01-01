"""Measure a one-statement shadow check in a disposable 100-product Woo catalog."""

import argparse
import hashlib
import itertools
import json
import secrets
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from tools import board, publish_board, pulse
from tools.sale_times import require

from . import board_woo as base
from . import pulse_sql as lab

REPORT = base.REPORT.with_name("trail-woo.json")
RESOLVED = base.REPORT.with_name("trail-woo-resolved.json")
# Only synthetic test roles on the local socket. No permanent changes to WordPress.
SCAN = """
if ($role==='trail_scan') {require __DIR__.'/../trail_woo_scan.php';exit(1);}
"""
ROLE = """
if ($role==='trail_change') {require __DIR__.'/../trail_woo.php';exit(1);}
if (is_file($dir.'/dynamic') || (is_file($dir.'/conditional') && in_array($role,['board','rest'],true))) {
    $method=get_option('ow_methods')['flat_rate'];
    add_filter('option_woocommerce_flat_rate_'.$method.'_settings',static function($value){
        $value['cost']='5500';
        return $value;
    });
}
if ($role==='trail_option') {
    $ow_boot_sql=$wpdb->num_queries;
    $ids=get_option('ow_methods');
    $rates=[];
    foreach (['free_shipping','flat_rate'] as $name) {
        $rates[]=get_option('woocommerce_'.$name.'_'.$ids[$name].'_settings');
    }
    ow_reply(['resolved'=>hash('sha256',serialize($rates))]);
}
"""
PLAN = [
    "base",
    "idle",
    "idle",
    "wc-price",
    "same",
    "idle",
    "title",
    "irrelevant",
    "raw-price",
    "idle",
    "transient",
    "raw-stock",
    "raw-in",
    "raw-sku",
    "raw-sku-back",
    "raw-private",
    "raw-publish",
    "raw-rate",
    "raw-method",
    "raw-method-back",
    "idle",
    "dynamic-on",
    "idle",
    "dynamic-off",
    "hooks-rate",
    "idle",
    "batch",
    "idle",
    "scheduled",
]
IDS = list(range(10, 110))
OPTION_PLAN = PLAN[:-2] + ["conditional-on", "idle", "conditional-off"]


def sig(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()


def measure(resolved=False):
    with (
        patch.object(base, "ENTRY", base.ENTRY + SCAN),
        patch.object(lab, "ROLE", ROLE + lab.ROLE),
        lab.shop() as (ask, file),
        tempfile.TemporaryDirectory() as tmp,
    ):
        ask("pulse_woo", op="activate")
        events = []
        data = {"versions": ask("versions"), "interval": 2, "events": events}
        flag = file.parent.parent / "dynamic"

        def cart():
            ans = ask("rest", id=10)
            return {k: ans[k] for k in ("status", "total", "shipping")}

        def capture():
            mark = secrets.token_hex(16)
            uri = base.path("include", IDS, mark).replace(
                base.FIELDS, publish_board.FIELDS
            )
            begin = base.now()
            answer = ask("board", op="get", uri=uri)
            end = base.now()
            products = json.loads(answer["body"])
            for product in products:
                product["permalink"] = product["permalink"].replace(
                    "http://offerwatch.invalid/", "https://offerwatch.invalid/", 1
                )
            ids = sorted(p["id"] for p in products)
            require(ids in (IDS, IDS[1:]))
            quotes = [
                p["extensions"][base.KEY] for p in products if p["extensions"][base.KEY]
            ]
            require(all(q["check"] == mark for q in quotes))
            quote = next((q for q in quotes if q["id"] == 10), None)
            facts = board.build(products, mark, end // 1000)
            row = next((r for r in facts["rows"] if r[0] == 10), None)
            event["reference"] = {
                "start": begin,
                "end": end,
                "ids": len(ids),
                "offered": len(quotes),
                "price_list": len(facts["rows"]),
                "first": quote and quote["total"],
                "listed": sum(row[2:4]) if row else None,
                "digest": sig(facts["rows"]) if ids == IDS else "incomplete",
                "quotes": sig(
                    [
                        (d["id"], d["sku"], d["total"], d["until"])
                        for d in sorted(quotes, key=lambda d: d["id"])
                    ]
                ),
                "sql": answer["sql"]["total"],
                "bytes": answer["bytes"],
            }
            return facts

        def read(include):
            require(include == ",".join(map(str, IDS)))
            event["publisher_get"] = True
            value = capture()
            board.require(event["reference"]["ids"] == 100)
            return value

        worker = pulse.Publisher(file.parent, Path(tmp), read)

        def mutation(name):
            if name in ("idle", "base"):
                return
            if name == "dynamic-on":
                flag.write_text("synthetic")
            elif name == "dynamic-off":
                flag.unlink()
            elif name == "conditional-on":
                flag.with_name("conditional").write_text("synthetic")
            elif name == "conditional-off":
                flag.with_name("conditional").unlink()
            elif name == "hooks-rate":
                ask("terms", cost=3000, threshold=100000)
            elif name == "transient":
                start = base.now()
                ask("trail_change", op=name)
                mid = cart()
                ask("trail_change", op="rollback")
                data["transient"] = {"start": start, "cart": mid, "end": base.now()}
            else:
                reply = ask("trail_change", op=name)
                if name == "scheduled":
                    data["sale"] = reply

        def tick(name):
            stamp = base.now()
            survey = ask("trail_scan")
            duration = base.now() - stamp
            before = pulse.marker(file.parent, int(time.time()))
            event = {
                "action": name,
                "at": stamp,
                "process_ms": duration,
                "scan": survey,
                "tag": sig(before["tag"]),
                "next": before["next"],
                "publisher_get": False,
            }
            if resolved:
                start = base.now()
                event["wp"] = ask("trail_option")
                event["wp"]["ms"] = base.now() - start
            return event

        deadline = time.monotonic()
        plan = OPTION_PLAN if resolved else PLAN
        for n in range(len(plan) if resolved else 90):
            name = plan[n] if n < len(plan) else "idle"
            mutation(name)
            time.sleep(max(0, deadline - time.monotonic()))
            deadline += 2
            event = tick(name)
            try:
                event["publisher"] = worker.tick()
            except pulse.ERRORS:
                require(event.get("reference", {}).get("ids") == 99)
                event["publisher"] = "incomplete"
            if "reference" not in event:
                capture()
            after = pulse.marker(file.parent, int(time.time()))
            event["observer_changed_tag"] = sig(after["tag"]) != event["tag"]
            if name != "idle" or after["next"] or data.get("sale"):
                event["cart"] = cart()
            events.append(event)
            ref = event["reference"]
            print(
                n,
                name,
                event["publisher"],
                ref["listed"],
                ref["first"],
                event["scan"]["select_us"],
                event["at"],
                ref["end"] - event["at"],
                flush=True,
            )
            if data.get("sale") and event["at"] >= (data["sale"]["end"] + 5) * 1000:
                break
        data["orders"] = ask("orders")["count"]
        return data


def changes(events):
    """Use the public row set (including cutoff), excluding reader time and markers."""
    return [
        i
        for i in range(1, len(events))
        if events[i]["reference"]["digest"] != events[i - 1]["reference"]["digest"]
    ]


def score(events, method):
    """Shadow invalidations against actual per-tick observations. A miss never grants permission."""
    selected = []
    stale = []
    paused = []
    prior = None
    held = None
    incomplete = False
    sql = 0
    bytes_read = 0
    blocked = 0
    for index, event in enumerate(events):
        scan = event["scan"]
        ref = event["reference"]
        baseline = event["publisher"]
        state = scan["state"]
        clock = scan["phase"]
        key = {
            "all": index,
            "latest": scan["latest"],
            "stamps": scan["stamps"],
            "hook": event["tag"],
            "state": state,
            "clock": (state, clock),
            "lead": (state, clock),
            "live": None,
            "add_scan": (state, clock),
            "add_options": (state, clock, event.get("wp", {}).get("resolved")),
        }[method]
        request = key != prior or incomplete
        # Post-hoc detector sensitivity only. This never overrides Publisher.pause.
        if method == "lead" and event["next"] == scan["now"] + 1:
            request = True
        prior = key
        if method in ("live", "add_scan", "add_options"):
            if method == "live" or baseline != "quiet":
                request = event["publisher_get"]
            if baseline in ("retry", "edge", "incomplete"):
                paused.append(index)
                held = None
            elif event["publisher_get"]:
                request = True
        if request:
            selected.append(index)
            bytes_read += ref["bytes"]
            sql += ref["sql"]
            incomplete = ref["ids"] != len(IDS)
            if incomplete:
                blocked += 1
            if index not in paused:
                held = None if incomplete else ref["digest"]
        if held is not None and held != ref["digest"]:
            stale.append(index)
    targets = changes(events)
    extra = (
        len(events)
        if method
        in ("latest", "stamps", "state", "clock", "lead", "add_scan", "add_options")
        else 0
    )
    if method == "add_options":
        extra += sum(e["wp"]["sql"]["total"] for e in events)
    return {
        "gets": len(selected),
        "sql": sql + extra,
        "api_body_bytes": bytes_read,
        "incomplete": blocked,
        "paused": len(paused),
        "stale_ticks": stale,
        "unchanged_gets": [i for i in selected if i and i not in targets],
        "missed_transitions": [i for i in targets if i not in selected],
        "selected": selected,
    }


def grade(data):
    events = data["events"]
    require(data["orders"] == 0 and data["interval"] == 2)
    resolved = "wp" in events[0]
    if resolved:
        require([e["action"] for e in events] == OPTION_PLAN)
        require(all(e["wp"]["sql"]["total"] > 0 for e in events))
    else:
        require([e["action"] for e in events[: len(PLAN)]] == PLAN)
        require(all(e["action"] == "idle" for e in events[len(PLAN) :]))
        require(events[-1]["at"] >= (data["sale"]["end"] + 5) * 1000)
    require(events[-1]["at"] - events[0]["at"] < 300000)
    slots = {e["action"]: e for e in events}
    require(slots["raw-price"]["cart"]["total"] == 100500)
    require(slots["raw-rate"]["cart"]["total"] == 99000)
    require(slots["dynamic-on"]["cart"]["total"] == 102000)
    require(slots["dynamic-off"]["cart"]["total"] == 99000)
    require(data["transient"]["cart"]["total"] == 95000)
    require(slots["raw-private"]["reference"]["ids"] == 99)
    require(slots["raw-method"]["cart"]["status"] == "no_shipping")
    require(slots["raw-stock"]["cart"]["status"] == "unavailable")
    require(slots["raw-sku"]["reference"]["first"] is None)
    if resolved:
        require(slots["conditional-on"]["cart"]["total"] == 102510)
        require(slots["conditional-off"]["cart"]["total"] == 100010)
    for a, b in itertools.pairwise(events):
        require(a["reference"]["end"] < b["at"])
        if b["action"].startswith("raw-"):
            require(a["scan"]["state"] != b["scan"]["state"])
            require(a["scan"]["stamps"] == b["scan"]["stamps"])
            require(a["tag"] == b["tag"])
        if b["action"] in (
            "dynamic-on",
            "dynamic-off",
            "conditional-on",
            "conditional-off",
        ):
            require(a["scan"]["state"] == b["scan"]["state"])
            require(a["reference"]["digest"] != b["reference"]["digest"])
    for e in events:
        s = e["scan"]
        r = e["reference"]
        require(e["at"] <= r["start"] <= r["end"])
        require(e["at"] // 1000 <= s["now"] <= r["start"] // 1000)
        require(100 <= s["rows"] and s["payload"] > 0 and r["sql"] > 0)
        require(
            e["publisher_get"]
            == (e["publisher"] in ("refresh", "retry", "audit", "incomplete"))
        )
        if "cart" in e and r["first"] is not None and e["action"] != "idle":
            require(e["cart"]["total"] == r["first"])

    def span(values):
        series = list(values)
        return [min(series), statistics.median(series), max(series)]

    return {
        "ticks": len(events),
        "transition_ticks": changes(events),
        "interval_ms": span(b["at"] - a["at"] for a, b in itertools.pairwise(events)),
        "scan": {
            key: span(e["scan"][key] for e in events)
            for key in ("select_us", "digest_us", "connect_us", "rows", "payload")
        },
        "process_ms": span(e["process_ms"] for e in events),
        "api_ms": span(e["reference"]["end"] - e["reference"]["start"] for e in events),
        "observer_tag_changes": [
            i for i, e in enumerate(events) if e["observer_changed_tag"]
        ],
        "methods": {
            m: score(events, m)
            for m in (
                "all",
                "latest",
                "stamps",
                "hook",
                "state",
                "clock",
                "lead",
                "live",
                "add_scan",
                *(("add_options",) if resolved else ()),
            )
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--resolved", action="store_true")
    args = cli.parse_args()
    path = RESOLVED if args.resolved else REPORT
    report = measure(args.resolved) if args.measure else json.loads(path.read_bytes())
    summary = grade(report)
    print(json.dumps(summary))
    if args.measure:
        path.write_text(json.dumps(report, indent=2) + "\n")
