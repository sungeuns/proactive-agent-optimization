"""Read actual WooCommerce write notifications. No remote connections or installed shop."""

import gzip
import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstdesk as native

from . import catch_renew_firstdesk_seller_live as live

ROOT = live.runtime.ROOT
HERE = Path(__file__).resolve().parent
PLAN = ROOT / "research/catch-renew-firstrelay-native-plan.ko.md"
BOOT = live.runtime.HERE / "bootstrap.php"
PHP = HERE / "catch_renew_firstrelay_native.php"
RUNNER = HERE / "catch_renew_firstrelay_native_run.sh"
STEPS = [
    "quiet",
    "noop",
    "rename",
    "up",
    "down",
    "out",
    "back",
    "new",
    "draft",
    "publish",
    "delete",
    "feeUp",
    "feeDown",
    "arm",
    "startDue",
    "startJob",
    "endDue",
    "endJob",
    "gap",
    "quiet",
    "undo",
    "quickUp",
    "quickDown",
    "blind",
    "quiet",
    "repair",
    "burst",
]
need = native.need


def pins():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            BOOT,
            PHP,
            RUNNER,
            Path(__file__),
            Path(live.__file__),
            Path(live.runtime.__file__),
            Path(native.__file__),
            HERE / "catch_renew_firstinbox_store.php",
        )
    }


def setup(folder):
    live.prepare(folder)
    text = (folder / "store.php").read_text()
    key = "$op=$input['op'];"
    need(text.count(key) == 1)
    (folder / "store.php").write_text(
        text.replace(key, key + "\nrequire __DIR__.'/relay.php';")
    )
    (folder / "relay.php").write_bytes(PHP.read_bytes())
    boot = folder / "bootstrap.php"
    text = boot.read_text()
    k = "($input['op']??'')==='products'"
    need(text.count(k) == 1)
    boot.write_text(
        text.replace(k, "in_array($input['op']??'',['products','relay_get'],true)")
    )


def observe(ask):
    def api(op, **kwargs):
        return ask("firstinbox", op="relay_" + op, **kwargs)

    seed = api("init")
    cold = api("cold")
    ids = seed["ids"]
    lookup = {i: f"INBOX-{slot}" for slot, i in enumerate(ids)}
    agenda = {i: {t for t in dates if t} for i, dates in zip(ids, cold[2], strict=True)}

    def read(page=1, include=None):
        t, u, status, n, p, q, body, fee = api("get", page=page, include=include or [])
        raw = body.encode()
        items = native.native(raw)
        converted = native.reduce_items(items)
        need(len(items) == len(converted))
        rows = []
        for item in items:
            i = item["id"]
            if i not in lookup:
                need(item["sku"] == "INBOX-205")
                lookup[i] = item["sku"]
            need(lookup[i] == item["sku"] and converted[item["sku"]][0] == i)
            rows.append([i, converted[item["sku"]][1]])
        return [
            t,
            u,
            status,
            n,
            p,
            q,
            len(raw),
            len(gzip.compress(raw, compresslevel=6, mtime=0)),
            sha256(raw).hexdigest(),
            fee,
            rows,
        ]

    def full():
        first = read()
        return [first] + [read(page) for page in range(2, first[4] + 1)]

    def selected(targets):
        seq = sorted(targets)
        return [read(include=seq[j : j + 100]) for j in range(0, len(seq), 100)]

    data = {
        "version": ask("versions"),
        "seed": seed,
        "cold": cold,
        "initial": full(),
        "edits": [],
    }
    start = end = 0
    cursor = 0
    for kind in STEPS:
        if kind == "startDue":
            time.sleep(max(0, start + 1 - time.time()))
        if kind == "endDue":
            time.sleep(max(0, end + 1 - time.time()))
        record = api("mutate", kind=kind)
        if kind == "arm":
            start, end = record[0] + 6, record[0] + 15
        head, tail = api("log", cursor=cursor)
        entries = [json.loads(line) for line in tail.splitlines()]
        need(
            (head - cursor) == record[3] == len(tail.encode())
            and len(entries) == record[2]
        )
        cursor = head
        poll = int(time.time())
        targets = set()
        for tag, i, info in entries:
            if tag != "fee":
                targets.add(i)
            if tag in ("new", "update"):
                agenda[i] = {t for t in info[-2:] if t and t > poll}
            if tag in ("delete", "trash"):
                agenda.pop(i, None)
        due = sorted(i for i, dates in agenda.items() if any(t <= poll for t in dates))
        for i in due:
            agenda[i] = {t for t in agenda[i] if t > poll}
        witness = full()
        requested = sorted(targets.union(due))
        reads = selected(requested)
        checkpoint = (
            full()
            if kind == "quiet"
            and data["edits"]
            and data["edits"][-1]["kind"] == "blind"
            else []
        )
        entry = {
            "kind": kind,
            "write": record,
            "poll": poll,
            "head": head,
            "entries": entries,
            "due": due,
            "ids": requested,
            "all": witness,
            "select": reads,
            "refresh": checkpoint,
        }
        if kind in ("feeUp", "feeDown"):
            entry["cart"] = ask("firstinbox", op="fresh", slot=0)
        data["edits"].append(entry)
    data["orders"] = ask("firstinbox", op="end")
    return data


def run(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        setup(folder)
        with (
            patch.object(live.runtime, "HERE", folder),
            live.runtime.store(zone, bytecode=True) as ask,
        ):
            return observe(ask)


if __name__ == "__main__":
    import sys

    need(len(sys.argv) == 2 and sys.argv[1] in ("UTC", "Asia/Seoul"))
    print(
        json.dumps(
            {"sources": pins(), "store": run(sys.argv[1])}, separators=(",", ":")
        )
    )
