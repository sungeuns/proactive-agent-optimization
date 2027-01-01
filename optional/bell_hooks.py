"""Compare actual WordPress save and cart callbacks in a disposable private Woo store."""

import argparse
import hashlib
import json
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import lead_woo as native
from . import mismatch_woo as seller

REPORT = native.REPORT.with_name("bell-hooks.json")
SOURCE = Path(__file__).with_suffix(".php")
PULSE = REPORT.parents[1] / "woocommerce/offerwatch-pulse/offerwatch-pulse.php"
ROLE = "if ($role==='bell_change') {ow_reply(bell_change($input['op']));}\n"
STEPS = (
    "init",
    "sale",
    "cheaper",
    "same",
    "title",
    "new",
    "same_fee",
    "rename",
    "disabled",
    "disabled_edit",
    "reenable",
    "lower",
    "delete",
    "delete_empty",
    "fee-on",
    "idle",
    "fee-off",
    "announced_on",
    "announced_repeat",
    "announced_off",
    "rate_on",
    "rate_off",
    "minimum",
    "disable",
    "enable",
    "dearer",
    "raise_minimum",
    "again",
    "description",
    "discount_repeat",
    "schedule",
    "clock",
    "clear",
    "end",
)
CUSTOM = {
    "init",
    "new",
    "same_fee",
    "rename",
    "disabled",
    "disabled_edit",
    "reenable",
    "lower",
    "delete",
    "delete_empty",
    "idle",
    "announced_on",
    "announced_repeat",
    "announced_off",
    "rate_on",
    "rate_off",
    "schedule",
    "clock",
    "clear",
}


def now():
    return time.time_ns() // 1000


@contextmanager
def shop():
    original = native.runtime.store
    with tempfile.TemporaryDirectory(prefix="ow-bell-", dir="/tmp") as tmp:
        root = Path(tmp)
        pulse = root / "pulse"
        pulse.mkdir(mode=0o700)
        until = int(time.time()) + 1800

        @contextmanager
        def install(*args, **kwargs):
            file = native.runtime.HERE / "bootstrap.php"
            require(
                file.parent.parent == Path("/tmp")
                and file.parent.name.startswith("tmp")
            )
            old = file.read_text()
            marker = "ob_start();"
            require(old.count(marker) == 1)
            hook = f"""if (isset($input['bell_trace'])) {{
    define('OW_BELL_TMP',{json.dumps(tmp)});
    $GLOBALS['wp_filter']['muplugins_loaded'][5][]=['accepted_args'=>0,'function'=>static function() use ($input) {{
        require {json.dumps(str(SOURCE))};
        bell_init($input['bell_trace'],{until});
    }}];
}}
"""
            file.write_text(old.replace(marker, hook + marker))
            with original(*args, **kwargs) as request:
                yield request

        with (
            patch.object(native.runtime, "store", install),
            patch.object(native, "ROLE", native.ROLE + seller.ROLE + ROLE),
            native.shop() as (ask, _, _),
        ):

            def run(seq, role, **kw):
                start = now()
                result = ask(role, bell_trace=seq, **kw)
                end = now()
                trace = json.loads((root / f"trace-{seq}.json").read_bytes())
                return result, {"start": start, **trace, "returned": end}

            yield ask, run, pulse / "pulse.json"


def measure():
    rows = {}
    with shop() as (ask, run, pulse), ThreadPoolExecutor(max_workers=3) as pool:
        versions = ask("versions")
        tag = None
        due = 0

        def cart(seq, pid):
            reply, trace = run(seq, "lead_woo", op="cart", id=pid)
            require(
                reply["status"] == "added"
                and reply["id"] == pid
                and reply["tax"] == 0
                and reply["currency"] == "KRW"
            )
            return trace | {
                "values": [reply[k] for k in ("unit", "shipping", "fee", "total")]
            }

        for i, stage in enumerate(STEPS):
            if stage == "clock":
                time.sleep(max(0, (due + 30000 - now()) / 1e6))
            role = (
                "bell_change"
                if stage in CUSTOM
                else "lead_woo"
                if stage.startswith("fee-")
                else "mismatch_woo"
            )
            op = "sale" if stage == "discount_repeat" else stage
            reply, t = run(i * 4, role, op=op)
            if stage == "schedule":
                due = reply["due"]
            p = json.loads(pulse.read_bytes())
            require(p["ids"] == [11])
            changed = tag != p["tag"]
            tag = p["tag"]
            mtime = pulse.stat().st_mtime_ns // 1000
            require(not changed or t["start"] - 10000 <= mtime <= t["returned"])
            jobs = [
                pool.submit(cart, i * 4 + j, pid)
                for j, pid in enumerate((11, 11, 13), 1)
            ]
            samples = [j.result() for j in jobs]
            require(json.loads(pulse.read_bytes())["tag"] == tag)
            rows[stage] = {
                "write": t,
                "pulse": changed,
                "pulse_mtime": mtime,
                "quotes": samples,
            }
            print(
                stage,
                changed,
                [e[0] for e in t["events"]],
                samples[0]["values"],
                flush=True,
            )
        orders = ask("orders")["count"]
    return {
        "versions": versions,
        "pulse_sha256": hashlib.sha256(PULSE.read_bytes()).hexdigest(),
        "orders": orders,
        "due": due,
        "phases": rows,
    }


def signals(row, timer):
    names = {name for name, _ in row["write"]["events"]}
    product = "product:11" in names
    toggle = "toggle" in names
    validate = any(n.startswith("validate:") for n in names)
    attempted = any(n.startswith("pre:") for n in names)
    updated = any(n.startswith("updated:") for n in names)
    saved = updated or any(n.startswith(("added:", "deleted:")) for n in names)
    tariff = any(n.startswith("effective:") for n in names)
    filtered = tariff or toggle or "price" in names
    cooperative = filtered or "provider" in names or "deleted:deadline" in names
    return {
        "product": product,
        "product_shipping_filter": product or validate,
        "before_option": product or toggle or attempted,
        "after_update": product or toggle or updated,
        "option_lifecycle": product or toggle or saved,
        "pulse": row["pulse"],
        "pulse_and_packing": row["pulse"] or "effective:packing" in names,
        "filtered": filtered,
        "provider": cooperative,
        "provider_timer": cooperative or timer,
    }


def analyze(data):
    rows = data["phases"]
    require(tuple(rows) == STEPS and data["orders"] == 0)
    due = data["due"]
    require(
        max(q["returned"] for q in rows["schedule"]["quotes"])
        < due
        < rows["clock"]["write"]["start"]
    )
    totals = Counter()
    reads = Counter()
    policies = {}
    old = None
    last = 0
    for stage, row in rows.items():
        write = row["write"]
        require(last <= write["start"] and len(row["quotes"]) == 3)
        for request in (write, *row["quotes"]):
            t = [
                request["start"],
                *(s for _, s in request["events"]),
                request["end"],
                request["returned"],
            ]
            require(sorted(t) == t)
        for q in row["quotes"]:
            require(
                q["start"] >= write["returned"]
                and sum(q["values"][:3]) == q["values"][3]
            )
            reads.update(event for event, _ in q["events"])
        a, b, c = row["quotes"]
        require(a["values"] == b["values"] and c["values"][0] == 97000)
        require(
            not any(
                k in ("calc_fees", "rates", "after_total") for k, t in write["events"]
            )
        )
        current = a["values"][-1]
        if old is not None:
            changed = current != old
            crossed = (current <= 100000) != (old <= 100000)
            totals.update(
                steps=1,
                changes=int(changed),
                crossed=int(crossed),
                entries=int(crossed and current <= 100000),
            )
            for mode, hit in signals(row, last < due <= write["start"]).items():
                d = policies.setdefault(
                    mode,
                    {
                        "calls": 0,
                        "hits": 0,
                        "crossed": 0,
                        "entries": 0,
                        "misses": [],
                        "extra": [],
                    },
                )
                d["calls"] += int(hit)
                d["hits"] += int(hit and changed)
                d["crossed"] += int(hit and crossed)
                d["entries"] += int(hit and crossed and current <= 100000)
                if changed and not hit:
                    d["misses"].append(stage)
                if hit and not changed:
                    d["extra"].append(stage)
        old = current
        last = max(q["returned"] for q in row["quotes"])
    return {
        "totals": dict(totals),
        "cart_hook_counts": dict(reads),
        "signals": policies,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        report = measure()
        report["analysis"] = analyze(report)
        REPORT.write_text(json.dumps(report, indent=1) + "\n")
    record = json.loads(REPORT.read_bytes())
    replay = analyze(record)
    require(replay == record["analysis"])
    print(replay["totals"], replay["cart_hook_counts"])
    for label, d in replay["signals"].items():
        print(label, d["calls"], d["hits"], d["crossed"], d["entries"], d["extra"])
