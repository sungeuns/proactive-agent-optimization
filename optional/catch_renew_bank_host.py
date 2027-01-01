"""Read or reproduce the isolated OpenClaw and Dunst experiment."""

import hashlib
import itertools
import json
import subprocess
from pathlib import Path

from . import catch_finish_host as original

ROOT = Path(__file__).resolve().parents[1]
WORKER = Path(__file__).resolve().with_suffix(".cjs")
LIVE = WORKER.with_name("catch_renew_bank_host_live.py")
HELPER = ROOT / "optional/native_display.py"
ENCORE = ROOT / "tools/offerwatch_renew_encore.js"
PLAN = ROOT / "research/catch-renew-bank-host-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-bank-host.json"
SOURCES = (WORKER, LIVE, HELPER, ENCORE, PLAN)
EXIT = WORKER.with_name("catch_renew_bank_host_exit_live.py")
EXITPLAN = PLAN.with_name("catch-renew-bank-host-exit-plan.ko.md")
EXITS = OUT.with_name("catch-renew-bank-host-exit.json")
MATCH = "d8a95160b3c1b24903b045d28b1035091bca7500c169aea4ebc15129983ade57"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def measure(mode="all"):
    closing = mode == "exit"
    if mode not in ("exit", "all", "smoke"):
        raise ValueError("unknown mode")
    args = original.sandbox(ENCORE)
    args[args.index(original.WORKER)] = WORKER
    args[args.index("/lab/finish.pyz")] = "/lab/encore.js"
    args = args[:-3]
    for item, target in [
        (LIVE, "/lab/optional/live.py"),
        (HELPER, "/lab/optional/native_display.py"),
        (ROOT / "artifacts/native-tools", "/lab/artifacts/native-tools"),
        (Path("/etc"), "/etc"),
    ]:
        if item.resolve(strict=True) != item:
            raise ValueError("unexpected path")
        args += ["--ro-bind", item, target]
    if closing:
        args += ["--ro-bind", EXIT, "/lab/optional/exit.py"]
    args += [
        "--dir",
        "/tmp/.X11-unix",
        "--tmpfs",
        "/usr/share/glvnd/egl_vendor.d",
        "--ro-bind",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "--",
        "/usr/bin/python3",
        "-B",
        "/lab/optional/exit.py" if closing else "/lab/optional/live.py",
        mode,
    ]
    doc = json.loads(
        subprocess.check_output(args, stdin=subprocess.DEVNULL, env={}, timeout=240)
    )
    doc["sources"] = [
        sha(s.read_bytes())
        for s in (SOURCES + (EXIT, EXITPLAN) if closing else SOURCES)
    ]
    return doc


PIN = "e2dc8faaa52fe3e55cea3d16ec7fd14477e4ae4344f1dd821d4d450b18732ac8"
KINDS = ("expire", "bank", "now", "dense", "mismatch", "off", "idle")
SLOTS = (8, 10, 12)
CONSUME = {
    "expire": {8: "sent", 10: "spent", 12: "spent"},
    "bank": {8: "sent", 10: "sent", 12: "spent"},
    "now": {8: "sent", 10: "quiet", 12: "reject"},
    "dense": {8: "sent", 10: "sent", 12: "spent"},
    "mismatch": {8: "reject", 10: "sent", 12: "spent"},
    "off": {},
    "idle": {},
}
LINE = "offerwatch://bank/"


def need(ok):
    if not ok:
        raise ValueError("unexpected bank host evidence")


def compact(rows):
    return json.dumps(rows, separators=(",", ":"))


def expected_price(day):
    if day in (0, 8):
        return 100000
    if day in (7, 9, 11):
        return 102000
    if day >= 12:
        return 98000
    return 99000


def payload(row, kind, html, start):
    day, at = row["day"], row["at"]
    n = expected_price(day)
    rows = [
        ["Encore1", "Lab", "04524", day + 1],
        ["P", "Mug", at, n - 4000, 4000, 1, at + 1800, start],
    ]
    if kind not in ("now", "dense") and day in (1, 8, 10, 12):
        rows.append(["W", 1, day, expected_price(day - 1)])
    raw = compact(rows)
    if html:
        raw = (
            "<table>"
            + "".join(
                "<tr><td>" + "</td><td>".join(map(str, r)) + "</td></tr>" for r in rows
            )
            + "</table>"
        )
    need(raw == row["raw"])
    q = {
        "shop": "Lab",
        "zone": "04524",
        "sku": "Mug",
        "round": day + 1,
        "currency": "KRW",
        "quantity": 1,
        "until": at + 1800,
        "total": n + int(day == 8 and kind == "mismatch") if day in SLOTS else 0,
        "available": day in (8, 10),
    }
    need(q == row["quote"])
    return raw, sha(compact(q).encode())


def frames(row, shown, summary):
    sample = row["frames"]
    day = row["day"]
    need(len(sample) == (104 if day in SLOTS else 9))
    need(all(abs(t - 20 * i) < 70 for i, (t, _) in enumerate(sample)))
    need(all(0 < y[0] - x[0] <= 100 for x, y in itertools.pairwise(sample)))
    need(sample[0][0] >= 0 and sample[-1][0] >= (2000 if day in SLOTS else 150))
    summary["frames"] += len(sample)
    valid = str(expected_price(day))
    first = anchor = None
    length = 0
    for t, label in sample:
        if label == "unknown":
            summary["unknown"] += 1
        if not shown:
            need(label == "blank")
            continue
        need(label in ("blank", valid, "unknown"))
        if label != valid:
            anchor = None
            continue
        need(t < 1800)
        if first is None:
            first = t
        if anchor is None:
            anchor = t
        length = max(length, t - anchor)
    if shown:
        need(length >= 1000 and sample[-1][1] == "blank")
        summary["exact_ms"].append(length)
        summary["first_ms"].append(first)
        summary["last_ms"].append(max(t for t, s in sample if s == valid))


def expect_call(server, method, suffix):
    row = next(server, None)
    need(row and row[1:] == [method, *suffix])
    return row[0]


def audit_trial(trial, summary, pids, closing=False):
    kind, html = trial["kind"], trial["html"]
    label = "html" if html else "json"
    info = trial["runtime"]
    need(info["node"] == "v24.19.0" and info["openclaw"] == "2026.12.12")
    need(
        info["entry"] == original.EXPECTED["runtime_entry"]
        and info["owner"]
        == "bd06d0349ae8fc9dc67a9c31fefa6ee1fe6448db8ea7bca58ee36f7074198af7"
    )
    pids.extend((info["pid"], trial["seller"][0][-1], trial["cashier"][0][-1]))
    initial = trial["snapshots"][0]["at"]
    timestamps = []
    for key in ("seller", "cashier"):
        logs = trial[key]
        need(logs[0][1] == "start" and logs[1][1:] == ["list"])
        ts = [x[0] for x in logs]
        need(ts[0] >= initial and sorted(ts) == ts)
        timestamps.append(ts[1])
    seller = iter(trial["seller"][2:])
    cart = iter(trial["cashier"][2:])
    days = (
        [0, 1, 7, 8, 9, 10, 11, 12, 14]
        if kind == "dense"
        else [0, 1, 7, 8, 10, 11, 12, 14]
    )
    if closing:
        need(kind == "bank")
        days = days[:5]
    need([s["day"] for s in trial["snapshots"]] == days)
    records = trial["host"]
    need([r["day"] for r in records] == ([0] if kind == "idle" else days))
    need(max(timestamps) <= records[0]["at"])
    consumed = 0
    last_end = initial
    for i, row in enumerate(trial["snapshots"]):
        day = days[i]
        start = row["at"]
        need(start >= last_end)
        raw, checkout = payload(row, kind, html, initial)
        sent = start
        status = "enrolled"
        if i:
            sent = expect_call(seller, "sent", [day])
            need(start <= sent <= start + row["frames"][-1][0])
            summary["events"] += 1
            status = "off" if kind == "off" else CONSUME[kind].get(day, "quiet")
            if not closing or day != 10:
                frames(row, status == "sent", summary)
            last_end = start + row["frames"][-1][0]
        if i and kind == "idle":
            continue
        rec = records[i]
        sig = sha(raw.encode())
        need(
            rec["bytes"] == len(raw) and rec["hash"] == sig and rec["status"] == status
        )
        read_at = expect_call(seller, "read", [day, LINE + "price", sig])
        need(sent <= rec["at"] <= read_at <= rec["loaded"] <= rec["done"])
        if not i:
            last_end = rec["done"]
            continue
        need(rec["done"] <= last_end)
        summary["loaded_ms"].append(rec["loaded"] - start)
        totals = summary["totals"][kind][label]
        totals["reads"] += 1
        totals["bytes"] += len(raw)
        left = (1 if day <= 7 or kind == "expire" else 2) - consumed
        need(rec["before"] == left)
        if status in ("sent", "reject"):
            need(left >= 1)
            consumed += 1
            totals["checks"] += 1
            tick = expect_call(cart, "read", [day, LINE + "checkout", checkout])
            need(
                rec["cart"] == checkout
                and rec["loaded"]
                <= rec["debited"]
                <= tick
                <= rec["quoted"]
                <= rec["done"]
            )
            summary["cart_ms"].append(rec["quoted"] - start)
        else:
            need(not {"cart", "debited", "quoted"} & rec.keys())
        need(rec["left"] == left - int(status in ("sent", "reject")))
        if status == "sent":
            need(rec["notified"] > 0 and 1000 < rec["ttl"] <= 1600)
            need(rec["quoted"] <= start + 1600 - rec["ttl"] <= rec["done"])
            hits = [t for t, s in row["frames"] if s == str(expected_price(day))]
            if hits:
                need(start + hits[0] >= rec["quoted"])
                totals["shown"].append(day)
        else:
            need(not {"notified", "ttl"} & rec.keys())
    need(next(seller, None) is None and next(cart, None) is None)


def validate_images(doc):
    import base64
    import zlib

    references = {}
    for name, packed in doc["images"].items():
        stream = zlib.decompressobj()
        pixels = stream.decompress(
            base64.b64decode(packed, validate=True), 620 * 170 * 4 + 1
        )
        need(stream.eof and not stream.unused_data and len(pixels) == 620 * 170 * 4)
        references[name] = pixels
    names = {"blank", "100000", "100001", "99000", "99001", "98000", "98001"}
    need(set(references) == names and references["blank"] == bytes(620 * 170 * 4))
    need(
        len(doc["keys"]) == 7
        and doc["keys"] == {sha(v): k for k, v in references.items()}
    )
    for price in (98000, 99000, 100000):
        a = references[str(price)]
        b = references[str(price + 1)]
        changed = sum(a[i : i + 4] != b[i : i + 4] for i in range(0, len(a), 4))
        need(10 < changed < 750)


def empty():
    return {
        "events": 0,
        "frames": 0,
        "unknown": 0,
        "loaded_ms": [],
        "cart_ms": [],
        "first_ms": [],
        "last_ms": [],
        "exact_ms": [],
        "totals": {
            k: {
                m: {"reads": 0, "bytes": 0, "checks": 0, "shown": []}
                for m in ("html", "json")
            }
            for k in KINDS
        },
    }


def audit(doc):
    need(doc["sources"] == [sha(s.read_bytes()) for s in SOURCES])
    validate_images(doc)
    runs = doc["runs"]
    cases = [
        (kind, html)
        for i, kind in enumerate(KINDS)
        for html in ((True, False) if i % 2 == 0 else (False, True))
    ]
    need([(x["kind"], x["html"]) for x in runs] == cases)
    summary = empty()
    pids = []
    for trial in runs:
        audit_trial(trial, summary, pids)
    need(len(set(pids)) == 42 and min(pids) > 1)
    for name in ("loaded_ms", "cart_ms", "first_ms", "last_ms", "exact_ms"):
        t = summary[name]
        summary[name] = [len(t), min(t), max(t)]
    return summary


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


def read_exit():
    raw = EXITS.read_bytes()
    need(sha(raw) == MATCH)
    return json.loads(raw)


def audit_exit(doc, main):
    need(doc["sources"] == [sha(s.read_bytes()) for s in SOURCES + (EXIT, EXITPLAN)])
    need(
        doc["keys"]
        == {k: v for k, v in main["keys"].items() if v not in ("98000", "98001")}
    )
    rows = doc["runs"]
    cases = [
        (h, p, a)
        for h in (True, False)
        for p in (False, True)
        for a in ((False, True) if h else (True, False))
    ]
    need([(r["html"], r["pause"], r["assist"]) for r in rows] == cases)
    pids = []
    summary = empty()
    out = []
    for r in rows:
        audit_trial(r, summary, pids, closing=True)
        snap = r["snapshots"][-1]
        notice = r["host"][-1]
        start = snap["at"]
        need(notice["done"] < r["endRequest"] <= r["ended"] < start + 1000)
        need(400 <= r["endRequest"] - start < 500)
        if r["assist"]:
            helper = r["helper"]
            pids.append(helper["pid"])
            need(
                helper["id"] == notice["notified"]
                and notice["done"] <= helper["accepted"] < r["endRequest"]
            )
            need(start + 1600 <= helper["call"] <= helper["done"] < start + 1800)
        else:
            need("helper" not in r)
        t = snap["frames"]
        need(len(t) == 121 and t[-1][0] >= 2350)
        need(
            all(
                abs(at - 20 * i) < 70 and s in ("blank", "99000")
                for i, (at, s) in enumerate(t)
            )
        )
        need(all(0 < b[0] - a[0] <= 100 for a, b in itertools.pairwise(t)))
        summary["frames"] += len(t)
        seen = [at for at, k in t if k != "blank"]
        if r["pause"]:
            need(1960 <= r["unpaused"] - start < 2060)
            need(all(at + start >= r["unpaused"] for at in seen))
            need(not seen if r["assist"] else seen and seen[-1] == t[-1][0])
        else:
            need("unpaused" not in r and len(seen) > 1)
            need(seen[-1] < 1800 and seen[-1] - seen[0] >= 1000)
            need(all(s == "99000" for at, s in t if seen[0] <= at <= seen[-1]))
        out.append(
            {
                "ended": r["ended"] - start,
                "first": seen[0] if seen else None,
                "last": seen[-1] if seen else None,
                "expired": sum(at >= 1800 for at in seen),
            }
        )
    need(len(set(pids)) == 28 and min(pids) > 1)
    return {"frames": summary["frames"], "events": summary["events"], "exit": out}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = measure() if args.replay else read()
    print(json.dumps(audit(data), ensure_ascii=False))
    print(json.dumps(audit_exit(measure("exit") if args.replay else read_exit(), data)))
