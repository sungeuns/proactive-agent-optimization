"""Reconcile two local WooCommerce schedule experiments. No live dependencies."""

import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_pocket as pocket

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-cron.json"
PROBE = OUT.with_name("catch-renew-cron-probe.json")
PIN = "34d69478e447112815b3e044b95c229b91b06d8d5a8d1f0afc8444cb13c94e95"
NEW = "655d975e5c367d90aec103073ba69644db2453c0a97c381a2a33ae40b9c1e711"
ORIGINAL = (
    "optional/catch_renew_cron_live.py",
    "optional/catch_renew_cron.php",
    "optional/catch_renew_cron_run.sh",
    "research/catch-renew-cron-plan.ko.md",
    "optional/catch_renew_capture_live.py",
    "optional/catch_renew_capture.php",
    "optional/catch_renew_clerk.php",
    "optional/woo/runtime.py",
    "optional/woo/bootstrap.php",
    "optional/woo/patch.php",
    "tools/offerwatch_renew_capture.php",
)
LATER = (
    "optional/catch_renew_cron_compare.py",
    "optional/catch_renew_cron_compare_run.sh",
    "optional/catch_renew_cron_observer.php",
    "optional/catch_renew_cron_future.php",
    "research/catch-renew-cron-probe-plan.ko.md",
)
CASES = ("delayed", "batch", "same", "extend", "cancel", "return", "refresh")
EXTRA = ("future", "formula", "unseen")
SALE = 96000
REGULAR = 120000
ZONES = ("63122", "04524")
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n"
SEED = [1, 1, 0]


def need(ok):
    if not ok:
        raise ValueError("Unexpected scheduled offer record")


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def inputs(probe):
    return {name: digest(ROOT / name) for name in ORIGINAL + (LATER if probe else ())}


def capture(file, probe):
    return {
        "inputs": inputs(probe),
        "cases": [json.loads(line) for line in file.read_bytes().splitlines()],
    }


def read(file, pin):
    need(digest(file) == pin)
    return json.loads(file.read_bytes())


def guest(g, unit):
    need(g["begin"] <= g["start"] <= g["finish"] and g["counts"] == SEED)
    need(g["public"] == [unit, True, True])
    need(g["cart"] == [201, unit, 4000, unit + 4000])
    need(all(type(x) is int for x in g["cart"]))


def history_line(r, probe, basis, to=0, start=0):
    t = r["t"]
    need(type(t) is int and t <= r["end"] <= t + 1000 and r["end"] + 1000 < r["until"])
    need(r["fees"] == [4000, 4000] and r["available"] == 1)
    need(r["unit"] == (SALE if basis == "sale" else REGULAR))
    limit = to if basis == "sale" else start if basis == "future" else t + 30000
    need(r["until"] == min(t + 30000, limit))
    if probe:
        need([r["basis"], r["from"], r["to"]] == [basis, start, to])
        if basis == "elapsed":
            need(to > 0 and t >= to + 1000)
        if basis == "sale" and start:
            need(t >= start + 1000)
    else:
        need(
            r["first"] <= t
            and not r["recheck"]
            and r["queries"] > 0
            and r["read_us"] > 0
        )


def csv(rows, z):
    return HEADER + "".join(
        f"PocketLab,CL-101,{z},{n},{r['t']},{r['unit']},4000,1,{r['until']}\n"
        for n, r in enumerate(rows, 1)
    )


def opened(d, probe):
    need(d["seed"] == SEED and d["end"] == [0, 0, 0])
    v = d["versions"]
    need(v["wordpress"] == "7.2" and v["woocommerce"] == v["db_schema"] == "11.4.1")
    need(v["timezone"] == "Asia/Seoul")
    seed = d["baseline"]
    need(
        seed["counts"] == SEED
        and seed["changed"] == []
        and seed["rates"] == [True, True]
    )
    initial = d["initial"]
    need(not initial["stop"] and not initial["pending"])
    (row,) = initial["history"]
    history_line(row, probe, "regular")
    need(row["events"] == {"added_option": 2} and row["t"] >= seed["at"])
    return [row]


def public(x, rows, allow):
    data = x["public"]
    if not allow:
        need(data == {"status": "hold"})
        return
    need(
        data
        == {"status": "ok", "records": rows, "csv": {z: csv(rows, z) for z in ZONES}}
    )
    last = rows[-1]
    need(last["end"] <= x["after"] and x["after"] + 1000 < last["until"])
    need(last["unit"] + last["fees"][0] == x["guest"]["cart"][-1])


def observe(x, rows, allow, unit, meta, end, *, future=False):
    need(
        x["begin"]
        <= x["before"]
        <= x["after"]
        <= x["guest"]["begin"]
        <= x["guest"]["finish"]
        <= x["end"]
    )
    need(
        x["meta"] == x["edit"] == meta
        and x["view"] == unit
        and x["active"] is (unit == SALE)
    )
    need(x["deadline"] == end and x["sale"] == ("96000" if end or unit == SALE else ""))
    need(
        x["due"]
        is bool(not future and end and x["begin"] >= end + 1000 and meta != REGULAR)
    )
    guest(x["guest"], unit)
    public(x, rows, allow)


def decision(first, last):
    # Register only at the first discount, after the older high price.
    with tempfile.TemporaryDirectory() as tmp, patch.object(pocket, "now") as clock:
        path = Path(tmp).resolve() / "watch"
        clock.return_value = first["guest"]["finish"]
        pocket.start(path, first["public"]["csv"][ZONES[0]], 100000, True)
        if last["public"]["status"] != "ok":
            return "hold"
        clock.return_value = last["guest"]["finish"]
        return pocket.sync(path, last["public"]["csv"][ZONES[0]])["status"]


def schedule(name):
    seq = ["schedule", "sale"]
    if name in ("extend", "cancel"):
        seq.extend([name, "changed"])
    if name == "same":
        seq.append("run")
    seq.extend(["boundary", "later"])
    if name in ("delayed", "batch", "refresh"):
        seq.extend(["run" if name == "delayed" else name, "processed"])
    if name != "extend":
        seq.extend(["restore", "again"])
    return seq


def check(d, probe):
    name = d["case"]
    need(name in CASES and [s["tag"] for s in d["steps"]] == schedule(name))
    rows = opened(d, probe)
    due = d["due"]
    need(type(due) is int and due % 1000 == 0)
    prev = rows[0]["end"]
    pending = []
    stopped = False
    end = 0
    meta = REGULAR
    samples = {}
    counts = Counter()
    for s in d["steps"]:
        tag, x, flags = s["tag"], s["data"], s["flags"]
        lo, hi = s["begin"], s["end"]
        need(prev <= lo <= x["begin"] <= x["end"] <= hi)
        prev = hi
        if tag in ("schedule", "sale", "extend", "cancel", "changed"):
            need(hi < due - 1000)
        elif tag == "boundary" or tag == "run" and name == "same":
            need(due <= lo <= hi < due + 1000)
        else:
            need(lo >= due + 1000)
        addition = None
        if tag in (
            "schedule",
            "extend",
            "cancel",
            "restore",
            "run",
            "batch",
            "refresh",
        ):
            need(x["kind"] == tag and x["before"] == pending)
            if tag in ("schedule", "extend", "restore"):
                end = due + {"schedule": 0, "extend": 12000, "restore": 15000}[tag]
                if tag == "schedule":
                    need(4000 < end - x["begin"] <= 5000)
                need(x["target"] == end and len(x["after"]) == 1)
                job, deadline = x["after"][0]
                need(
                    type(job) is int
                    and job > 0
                    and deadline == end
                    and x["after"] != pending
                )
                pending = x["after"]
                meta = SALE
                addition = "sale"
            else:
                need(x["target"] is None)
            if tag == "cancel":
                meta, end, pending, addition = REGULAR, 0, [], "regular"
            if tag in ("run", "batch", "refresh"):
                stopped = not probe
                if tag != "refresh":
                    meta = REGULAR
                if name != "same":
                    addition = "elapsed"
            if tag == "run":
                need(
                    pending
                    and x["hook"] == "wc_product_end_scheduled_sale"
                    and x["job"] == "complete"
                )
                pending = []
            elif tag == "batch":
                need(x["hook"] == "woocommerce_scheduled_sales" and x["job"] is None)
            else:
                need(x["hook"] is None and x["job"] is None)
            need(x["after"] == pending and x["fired"] == int(tag in ("run", "batch")))
        else:
            samples[tag] = x
            need(x["pending"] == pending)
            if tag == "later" and probe and name not in ("extend", "cancel"):
                addition = "elapsed"
        if stopped:
            addition = None
        if addition:
            row = flags["history"][-1]
            history_line(row, probe, addition, end)
            event = {"later": "expiry_read", "refresh": "refresh"}.get(
                tag, "woocommerce_update_product"
            )
            need(row["events"] == {event: 1} and lo <= row["t"] <= row["end"] <= hi)
            if tag == "later":
                need(x["before"] <= row["t"] <= row["end"] <= x["after"])
            rows.append(row)
        need(flags == {"stop": stopped, "pending": stopped, "history": rows})
        if tag in samples:
            unit = SALE if end and hi < end + 1000 else REGULAR
            allow = not stopped and hi + 1000 < rows[-1]["until"]
            observe(x, rows, allow, unit, meta, end)
            counts[x["public"]["status"]] += 1
            if tag == "later":
                need(hi <= d["check"]["begin"])
                guest(d["check"], unit)
                prev = d["check"]["finish"]
    outcome = decision(samples["sale"], samples.get("again", samples["later"]))
    need(outcome in ("ask", "skip", "hold"))
    return {
        "case": name,
        "ok": counts["ok"],
        "hold": counts["hold"],
        "stopped": stopped,
        "regular": samples["later"]["guest"]["cart"][-1] > 100000,
        "regular_export": samples["later"]["public"]["status"] == "ok"
        and samples["later"]["view"] == REGULAR,
        "reentry": outcome,
        "rows": len(rows),
        "deadline_ms": samples["boundary"]["guest"]["finish"] - due,
        "after_ms": samples["later"]["guest"]["finish"] - due,
    }


def extra(d, probe):
    name = d["case"]
    rows = opened(d, probe)
    need(name in EXTRA)
    output = []
    if name == "unseen":
        due = d["schedule"]["data"]["target"]
        early = d["before"]["data"]
        check_guest = d["check"]
        need(early["end"] < due < due + 1000 <= check_guest["begin"])
        guest(check_guest, REGULAR)
        need(check_guest["finish"] <= d["restore"]["data"]["begin"])
        pending = []
        for action, at, stamp in (
            ("schedule", "before", due),
            ("restore", "after", due + 15000),
        ):
            step = d[action]
            task = step["data"]
            need(
                task["target"] == stamp
                and task["before"] == pending
                and task["kind"] == action
            )
            pending = task["after"]
            need(len(pending) == 1 and pending[0][1] == stamp)
            r = step["flags"]["history"][-1]
            history_line(r, probe, "sale", stamp)
            need(
                r["events"] == {"woocommerce_update_product": 1}
                and r["t"] >= task["begin"]
            )
            rows.append(r)
            need(
                step["flags"]
                == d[at]["flags"]
                == {"history": rows, "pending": False, "stop": False}
            )
            x = d[at]["data"]
            need(x["pending"] == pending and x["begin"] >= task["end"])
            observe(x, rows, True, SALE, SALE, stamp)
        return decision(early, d["after"]["data"])
    if name == "formula":
        x = d["after"]["data"]
        need(d["formula"]["rates"] == [True, True] and d["formula"]["at"] <= x["begin"])
        need(d["after"]["flags"] == {"history": rows, "stop": True, "pending": True})
        observe(x, rows, False, SALE, SALE, 0)
        return x["public"]["status"]
    task = d["schedule"]
    start, end = task["start"], task["end"]
    need(start % 1000 == 0 and end == start + 14000)
    need(rows[0]["end"] <= task["begin"] <= task["finish"] < start)
    for tag in ("before", "boundary", "after"):
        step = d[tag]
        x = step["data"]
        if tag == "before":
            need(task["finish"] <= x["begin"] <= x["end"] < start - 1000)
        elif tag == "boundary":
            need(start <= x["begin"] <= x["end"] < start + 1000)
        else:
            need(start + 1000 <= x["begin"] <= x["end"] < end - 1000)
        if probe and tag != "boundary":
            r = step["flags"]["history"][-1]
            history_line(r, probe, "future" if tag == "before" else "sale", end, start)
            if tag == "before":
                need(
                    task["begin"] <= r["t"] <= r["end"] <= x["begin"]
                    and r["events"] == {"woocommerce_update_product": 1}
                )
            else:
                need(
                    x["before"] <= r["t"] <= r["end"] <= x["after"]
                    and r["events"] == {"expiry_read": 1}
                )
            rows.append(r)
        need(
            step["flags"] == {"history": rows, "stop": not probe, "pending": not probe}
        )
        need(len(x["pending"]) == 1 and x["pending"][0][1] == end)
        observe(
            x,
            rows,
            probe and tag != "boundary",
            REGULAR if tag == "before" else SALE,
            REGULAR,
            end,
            future=True,
        )
        output.append(x["public"]["status"])
    return output


def audit(original, later):
    need(original["inputs"] == inputs(False) and later["inputs"] == inputs(True))
    need([d["case"] for d in original["cases"]] == list(CASES))
    pairs = [(True, name) for name in CASES + EXTRA] + [(False, name) for name in EXTRA]
    need(len(later["cases"]) == len(pairs))
    first = [check(d, False) for d in original["cases"]]
    new = []
    controls = {"original": {}, "probe": {}}
    for (probe, name), item in zip(pairs, later["cases"], strict=True):
        d = item["record"]
        need(item["probe"] is probe and d["case"] == name)
        if name in CASES:
            new.append(check(d, probe))
        else:
            controls["probe" if probe else "original"][name] = extra(d, probe)
    return {"original": first, "probe": new, "controls": controls}


def verified():
    return audit(read(OUT, PIN), read(PROBE, NEW))


def totals(rows):
    result = {
        k: sum(r[k] for r in rows)
        for k in ("ok", "hold", "stopped", "regular", "regular_export", "rows")
    }
    result["asks"] = sum(r["reentry"] == "ask" for r in rows)
    return result


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--replay":
        data = audit(
            capture(Path(sys.argv[2]), False), capture(Path(sys.argv[3]), True)
        )
    else:
        need(len(sys.argv) == 1)
        data = verified()
    for k in ("original", "probe"):
        print(k, totals(data[k]))
    print("controls", data["controls"])
