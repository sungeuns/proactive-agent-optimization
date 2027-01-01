"""Check conditional delivery against independently reopened local databases."""

import json
import sys
from collections import Counter

from . import catch_renew_backstop as lab
from . import catch_renew_backstop_receipt_capture as capture
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "4c1e9dbf9cc6880bf43e2b640f2437b14ffe23a78b20519bfea6183bef6431ca",
    "repeat": "615dad15db721e75253af8142941faa14673169d75824c0b69488b86f40c99e3",
}
OUT = capture.path("first").with_name("catch-renew-backstop-receipt.json")
POLICIES = {"single": None, "always": "ledger", "http": "direct", "receipt": "both"}


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    trace = json.loads(raw)
    same(trace["sources"], capture.sources(), "store sources")
    need(trace["mode"] == mode)
    return trace["shop"]


def audit(shop, mode):
    lab.prior.prev.wc.validate_install(shop)
    reg = shop["registration"]
    same(
        reg["registration"], {arm: [201, "wp_api_v3"] for arm in lab.ARMS}, "registered"
    )
    need(not lab.pending(reg) and sorted(shop["pings"]) == sorted(lab.ARMS))
    clock = reg["end"]
    failures = Counter()
    before = None
    ids = set()
    db = []
    events = []
    need(len(shop["batches"]) == 60)
    for seq, batch in enumerate(shop["batches"], 1):
        pair = (seq + 1) // 2
        if mode == "repeat":
            pair = 31 - pair
        need(batch["pair"] == pair)
        amount = 105000 if seq % 2 else 100000
        saved, first, backup = batch["sale"], batch["primary"], batch["backup"]
        (record,) = saved["updates"]
        t = record[1]
        same(record, [seq, t, amount, 1], "new price")
        need(
            clock
            <= saved["start"]
            <= t
            <= saved["end"]
            <= first["start"]
            <= first["end"]
            <= backup["start"]
        )
        need(
            saved["op"] == "save"
            and not saved["jobs"]
            and not saved["workers"]
            and not saved["responses"]
        )
        same(
            sorted(saved["eligible"]),
            [["ledger", lab.SKU], ["queue", lab.SKU]],
            "primary and control only",
        )
        for row in (saved, first, backup):
            same(row["state"], [amount - 4000, amount - 4000, 0, 0, False], "price")
            need(not row["schedule"])
        tasks = lab.pending(saved)
        need(set(tasks) == {"queue", "ledger"})
        fault = pair if amount == 100000 else 0
        failed = fault in (3, 27)
        missing = fault in (3, 9, 15, 27)
        header = (
            ""
            if fault in (3, 9, 21, 27)
            else lab.SKU + "." + str(seq - int(fault == 15))
        )
        same(first["ack"], [503 if failed else 204, header, seq], "primary reply")
        expected = set()
        if failed:
            expected.add("direct")
        if failed or header != f"{lab.SKU}.{seq}":
            expected.add("both")
        extras = first.get("extra", {})
        same(sorted(extras), sorted(expected), "new jobs")
        for arm, tid in extras.items():
            entry = lab.pending(first)[arm]
            need(
                entry[0] == tid
                and first["start"] // 1000 <= entry[1] // 1000 <= first["end"] // 1000
            )
            tasks[arm] = entry
        for tid, _due in tasks.values():
            need(tid not in ids)
            ids.add(tid)
        packets = batch["packets"]
        wire = iter(
            [{k: v for k, v in p.items() if k not in ("saved", "ack")} for p in packets]
        )
        lab.delivery(
            first,
            wire,
            ("queue",),
            record,
            before,
            ("queue",) if failed else (),
            failures,
            tasks,
            0,
        )
        lab.delivery(
            backup,
            wire,
            ["ledger", *expected],
            record,
            before,
            lab.ARMS if fault == 27 else (),
            failures,
            tasks,
            0,
        )
        need(not tasks and next(wire, None) is None)
        for p, response in zip(
            packets, first["responses"] + backup["responses"], strict=True
        ):
            arm = p["arm"]
            saved_at = p["saved"]
            committed = not missing if arm == "queue" else fault != 27
            need(
                p["ack"]
                == (
                    header
                    if arm == "queue"
                    else f"{lab.SKU}.{seq}"
                    if committed
                    else ""
                )
            )
            if committed:
                need(type(saved_at) is int and p["received"] <= saved_at <= response[4])
                db.append([arm, *record])
            else:
                need(saved_at is None)
        events.append(packets)
        before = record
        clock = backup["end"]
    same(shop["rows"], sorted(db, key=lambda r: (r[1], r[0])), "committed rows")
    return events


def measure(events, other):
    kept = deadline = sent = extra = duplicate = backup_bytes = total_bytes = 0
    for packets in events:
        scope = [p for p in packets if p["arm"] in ("queue", other)]
        sent += len(scope)
        total_bytes += sum(p["size"] for p in scope)
        extra += len(scope) - 1
        backup_bytes += sum(p["size"] for p in scope[1:])
        stored = [p for p in scope if p["saved"] is not None]
        kept += bool(stored)
        deadline += any(p["saved"] < p["end"] for p in stored)
        duplicate += len(stored) > 1
    return {
        "updates": len(events),
        "posts": sent,
        "backup": extra,
        "bodyBytes": total_bytes,
        "backupBytes": backup_bytes,
        "stored": kept,
        "storedIn4s": deadline,
        "alsoStoredOnBackup": duplicate,
    }


def payload():
    events = [e for mode in PINS for e in audit(read(mode), mode)]
    result = {
        "sources": PINS,
        "methods": {name: measure(events, arm) for name, arm in POLICIES.items()},
        "dropsOnly": {
            name: measure([e for e in events if e[0]["record"][2] == 100000], arm)
            for name, arm in POLICIES.items()
        },
    }
    return (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_bytes(data)
    need(data == OUT.read_bytes())
    print(OUT.name, sha(data))


if __name__ == "__main__":
    main()
