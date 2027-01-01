"""Load native WordPress test posts before and after a worker restart. Local experiment."""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from tools.cart_window import evaluate, reserve
from tools.sale_card import FIELDS, LAYOUTS, STYLES, inspect_card, render
from tools.sale_times import iso, parse_time

from .woo.runtime import ROOT, store

REPORT = ROOT / "results/return-card.json"
PAIRED = REPORT.with_name("return-card-paired.json")
ROLES = ("admin", "author")
READERS = {
    "fixed": "plain",
    "all": "plain",
    "micro": "micro",
    "jsonld": "jsonld",
    "labels": "labels",
    "both": "both",
    "fallback": "both",
}
CASES = (
    "open",
    "late",
    "next",
    "over",
    "revoked",
    "cap",
    "stale",
    "new_total",
    "new_fee",
    "shortened",
    "stopped",
    "earlier_limit",
)
# Independent checkout state at the display gate. A corrected total may still be eligible.
ELIGIBLE = {"open": 99000, "new_total": 98000, "earlier_limit": 99000}
INSTANCE = "00000000-1111-4000-8000-000000000001"
HEADER = "a" * 32


def require(ok):
    if not ok:
        raise ValueError("Store, clock or isolated display evidence changed")


def stamp(value):
    return iso(datetime.fromtimestamp(value, timezone.utc))


def terms(t, kind, old=False):
    return dict(
        zip(
            FIELDS,
            (
                "LAMP-1",
                "event-5" if not old and kind == "next" else "event-4",
                "105000" if old else "95000",
                "KRW",
                stamp(t - 3600),
                stamp(t + (40 if old or kind == "late" else 240)),
            ),
            strict=True,
        )
    )


def cards(t, old):
    return {
        f"{layout}-{style}-{kind}": render(
            terms(t, kind, old), style, "ko" if old else layout
        )
        for layout in LAYOUTS
        for style in STYLES
        for kind in ("open", "late", "next")
    }


def read(body, mode):
    # Body is from a controlled saved template. Strict offline check is separate.
    options = {"both": ("micro", "labels"), "fallback": ("micro", "labels", "all")}.get(
        mode, (mode,)
    )
    for method in options:
        try:
            return inspect_card(body, method)
        except ValueError:
            pass
    return None


def readers(paired):
    if not paired:
        return READERS
    return {f"{mode}:{style}": style for mode in ("fixed", "all") for style in STYLES}


def follow(body, language):
    # Identical reader across conditions. Inspect the delivered HTML, never the arm.
    if "itemprop=" in body:
        return read(body, "micro")
    if "data-ow-card=" in body:
        return read(body, "labels")
    if "<script" in body:
        return read(body, "jsonld")
    return read(body, language)


def source_key(role, layout, reader, case):
    kind = case if case in ("late", "next") else "open"
    style = readers(":" in reader)[reader]
    return f"{role}-{layout}-{style}-{kind}"


def requests(paired=False):
    for role in ROLES:
        for reader in readers(paired):
            for layout in LAYOUTS:
                for case in CASES:
                    yield role, reader, layout, case


def approved(t):
    return {
        "permission": "demo",
        "sku": "LAMP-1",
        "id": 8,
        "start": t - 3600,
        "campaign": "event-4",
        "instance": INSTANCE,
        "active": True,
        "expires": t + 300,
        "lead": 60,
        "budget": 100000,
        "expected": HEADER,
    }


def merchant(t, now, case, final):
    # Fixed synthetic guest cart. The seller document is never the source of this data.
    shipping = 6000 if case == "over" or (final and case == "new_fee") else 4000
    if case == "new_total" and final:
        shipping = 3000
    fee = 95000 + shipping
    changed = (case == "shortened" and final) or case == "late"
    token = "b" * 32 if case == "stale" else HEADER
    return {
        "line_id": 8,
        "unit": 95000,
        "request": now,
        "quote": {
            "status": "ready",
            "currency": "KRW",
            "decimals": 0,
            "sku": "LAMP-1",
            "count": 1,
            "coupon_applied": False,
            "shipping": shipping,
            "discount": 0,
            "tax": 0,
            "total": fee,
        },
        "window": {
            "from": t - 3600,
            "until": t + (40 if changed else 240),
            "read": now,
            "check": token,
            "campaign": "event-5" if case == "next" else "event-4",
            "instance": INSTANCE,
        },
    }


def consider(db, t, watch, offer, case, now, final):
    if not offer:
        return "unknown", 0
    if case == "revoked" or (final and case == "stopped"):
        watch["active"] = False
    if case == "earlier_limit":
        watch["expires"] = t + 120
    if case == "cap":
        watch["expires"] = t + 40
    if not watch["active"] or watch["expires"] < now + watch["lead"]:
        return "consent", 0
    if (
        offer["sku"] != watch["sku"]
        or offer["identifier"] != watch["campaign"]
        or int(offer["price"]) > watch["budget"]
        or offer["validFrom"] != stamp(watch["start"])
        or int(parse_time(offer["validThrough"]).timestamp()) < now + watch["lead"]
    ):
        return "public", 0
    quote = merchant(t, now, case, final)
    if final:
        answer = reserve(db, watch, quote, now, now)
        return answer["status"], answer.get("total_krw", 0)
    status = evaluate(watch, quote, now, now)
    return status, quote["quote"]["total"] if status == "candidate" else 0


def work(folder, phase):
    db = sqlite3.connect(folder / "cases.sqlite")
    data = json.loads((folder / "input.json").read_bytes())
    t = data["base"]
    paired = data.get("paired", False)
    start = time.time_ns() // 1000000
    out = []
    try:
        with db:
            if phase == "approve":
                db.execute("CREATE TABLE grants(k TEXT PRIMARY KEY, grant_json TEXT)")
                for n, _ in enumerate(requests(paired)):
                    key = "watch-" + str(n)
                    db.execute(
                        "INSERT INTO grants VALUES(?,?)",
                        (key, json.dumps(approved(t) | {"permission": key})),
                    )
                return {
                    "count": db.execute("SELECT COUNT(*) FROM grants").fetchone()[0],
                    "start": start,
                }
            for n, (role, reader, layout, case) in enumerate(requests(paired)):
                row = db.execute(
                    "SELECT grant_json FROM grants WHERE k=?", ("watch-" + str(n),)
                ).fetchone()
                grant = json.loads(row[0])
                now = int(time.time())
                body = data["fresh"][source_key(role, layout, reader, case)]["body"]
                found = (
                    follow(body, reader.partition(":")[0])
                    if paired
                    else read(body, reader)
                )
                first, amount = consider(db, t, grant, found, case, now, False)
                status, price = (first, 0)
                if first == "candidate" and phase != "queued":
                    status, price = consider(
                        db, t, grant, found, case, int(time.time()), True
                    )
                elif phase == "queued":
                    price = amount
                out.append([first, status, price])
        return {"start": start, "finish": time.time_ns() // 1000000, "rows": out}
    finally:
        db.close()


def process(folder, phase):
    args = [sys.executable, "-B", "-m", "optional.return_card", "--worker", phase]
    p = subprocess.run(
        args,
        input=str(folder).encode(),
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=45,
    )
    return json.loads(p.stdout)


def screen(folder, stage, packet):
    result = subprocess.run(
        ["node", ROOT / "optional/return_card.cjs"],
        input=json.dumps(packet).encode(),
        cwd=ROOT,
        stdout=subprocess.PIPE,
        check=True,
        timeout=45,
    )
    display = json.loads(result.stdout)
    require(display["id"] == stage)
    return display


def capture(paired=False):
    with (
        tempfile.TemporaryDirectory(prefix="ow-card-") as wd,
        store(bytecode=True) as ask,
    ):
        folder = Path(wd)
        info = ask("versions")
        t = int(time.time())
        data = {"base": t, "versions": info, "paired": paired}
        data["initial"] = ask("sale_card", op="initial", cards=cards(t, True))
        data["old"] = ask("sale_card", op="read")
        (folder / "input.json").write_text(json.dumps(data))
        data["approval"] = process(folder, "approve")
        data["edit_ms"] = time.time_ns() // 1000000
        data["update"] = ask("sale_card", op="amend", cards=cards(t, False))
        data["fresh"] = ask("sale_card", op="read")
        (folder / "input.json").write_text(
            json.dumps({"base": t, "fresh": data["fresh"], "paired": paired})
        )
        # Each program exits. The second acceptance check sees the durable receipt.
        for name in ("queued", "final", "again"):
            data[name] = process(folder, name)
            packets = {"id": name, "amounts": [r[2] for r in data[name]["rows"]]}
            if name == "final":
                reference = cards(t, False)
                packets["expected"] = [
                    re.sub(
                        "<[^>]+>", "", reference[k.split("-", 1)[1]].split("</p>")[0]
                    )
                    for k in data["fresh"]
                ]
                packets["pages"] = [v["body"] for v in data["fresh"].values()]
            data[name]["screen"] = screen(folder, name, packets)
        data["orders"] = ask("orders")["count"]
    return data


def summarize(data, phase):
    total = {}
    rows = data[phase]["rows"]
    display = data[phase]["screen"]
    require(
        len(display["seen"]) == len(rows) and display["seen"] == [r[2] for r in rows]
    )
    for (role, reader, layout, case), (_, status, _), price in zip(
        requests(data.get("paired", False)), rows, display["seen"], strict=True
    ):
        row = total.setdefault(
            role + "-" + reader,
            Counter(eligible=0, correct=0, wrong=0, missed=0, unknown=0, duplicate=0),
        )
        expected = ELIGIBLE.get(case, 0) if phase != "again" else 0
        row["eligible"] += bool(expected)
        row["correct"] += price != 0 and expected == price
        row["wrong"] += price != 0 and expected != price
        row["missed"] += expected != 0 and price != expected
        row["unknown"] += status == "unknown"
        row["duplicate"] += status == "duplicate"
    return total


def verify(data):
    def digest(value):
        return (
            isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None
        )

    require(
        data["fingerprint"]
        == hashlib.sha256(json.dumps(data["fresh"]).encode()).hexdigest()
    )
    require(
        type(data["orders"]) is int
        and data["orders"] == 0
        and data["initial"] == data["update"]
    )
    require(
        data["initial"]
        == {
            "count": 120,
            "roles": {
                "admin": {"unfiltered": True, "filter": False},
                "author": {"unfiltered": False, "filter": True},
            },
        }
    )
    t = data["base"]
    paired = data.get("paired", False)
    require(type(paired) is bool)
    jobs = list(requests(paired))
    require(data["approval"]["count"] == len(jobs))
    require(
        t * 1000
        <= data["approval"]["start"]
        <= data["edit_ms"]
        <= data["queued"]["start"]
    )
    keys = [f"{role}-{suffix}" for role in ROLES for suffix in cards(t, False)]
    require(list(data["old"]) == list(data["fresh"]) == keys and len(keys) == 120)
    ids = [v["id"] for v in data["fresh"].values()]
    require(all(type(n) is int and n > 0 for n in ids) and len(set(ids)) == 120)
    for key, entry in data["fresh"].items():
        require(entry["id"] == data["old"][key]["id"])
        role, layout, style, kind = key.split("-")
        if role == "author":
            style = {"micro": "plain", "jsonld": "plain", "both": "labels"}.get(
                style, style
            )
        for stage in ("old", "fresh"):
            row = data[stage][key]
            old = stage == "old"
            fields = terms(t, kind, old)
            expected = render(fields, style, "ko" if old else layout)
            # WordPress can wrap the separate script block in a paragraph.
            body = (
                row["body"]
                .strip()
                .replace("<p><script", "<script")
                .replace("</script></p>", "</script>")
            )
            require(
                row["saved"].strip() == expected == body
                and inspect_card(row["body"]) == fields
            )
    screen = data["final"]["screen"]
    require(screen["visible_match"] == 120)
    if paired or "postPixels" in screen:
        pixels = screen.get("postPixels")
        require(
            isinstance(pixels, list) and len(pixels) == 120 and all(map(digest, pixels))
        )
        # Compare five styles within each role, layout and scenario. The two
        # roles also have identical visible text for a given layout/scenario.
        groups = {}
        for key, pixel in zip(keys, pixels, strict=True):
            _, layout, _, kind = key.split("-")
            require(groups.setdefault((layout, kind), pixel) == pixel)
        require(len(set(groups.values())) == 12)
    # Keep the per-job outcomes independent of the summary. Reordering two
    # equal-value decisions can otherwise preserve every count.
    initial_blocks = {
        "late": "public",
        "next": "public",
        "over": "cart",
        "revoked": "consent",
        "cap": "consent",
        "stale": "stale",
    }
    changes = {"new_fee": "cart", "shortened": "late", "stopped": "consent"}
    decisions = []
    for role, reader, layout, case in jobs:
        body = data["fresh"][source_key(role, layout, reader, case)]["body"]
        found = follow(body, reader.split(":")[0]) if paired else read(body, reader)
        early = initial_blocks.get(case, "candidate") if found else "unknown"
        final = changes.get(case, early) if found else early
        decisions.append((case, early, final))
    previous = data["edit_ms"]
    frames = set()
    for phase in ("queued", "final", "again"):
        record = data[phase]
        picture = record["screen"]
        require(
            previous
            <= record["start"]
            <= record["finish"]
            <= picture["from"]
            <= picture["to"]
            <= (t + 60) * 1000
        )
        refs = picture["refs"]
        require(picture["id"] == phase and picture["browser"] == screen["browser"])
        require(
            set(refs) == {"0", "98000", "99000", "99001"}
            and refs == screen["refs"]
            and len(set(refs.values())) == 4
            and all(map(digest, refs.values()))
        )
        require(digest(picture["frame"]) and picture["frame"] not in frames)
        frames.add(picture["frame"])
        require(all(type(value) is int for value in picture["seen"]))
        for (case, early, final), row in zip(decisions, record["rows"], strict=True):
            status = early if phase == "queued" else final
            price = 0
            if status == "candidate":
                if phase == "again":
                    status = "duplicate"
                else:
                    price = 99000 if phase == "queued" else ELIGIBLE[case]
            require(row == [early, status, price] and type(row[2]) is int)
        previous = picture["to"]
        require(data["summary"][phase] == summarize(data, phase))
    for role in ROLES:
        for reader in readers(paired):
            label = role + "-" + reader
            usable = reader not in ("micro", "jsonld") or role == "admin"
            n = 1 if reader == "fixed" else 4 if usable else 0
            if paired:
                mode, style = reader.split(":")
                text_only = style == "plain" or (
                    role == "author" and style in ("micro", "jsonld")
                )
                n = 1 if mode == "fixed" and text_only else 4
            a, b, c = (
                data["summary"][phase][label] for phase in ("queued", "final", "again")
            )
            require(a["correct"] == 2 * n and a["wrong"] == 4 * n)
            require(b["correct"] == 3 * n and b["wrong"] == 0)
            require(c["duplicate"] == 3 * n and c["wrong"] == 0)
    return data["summary"]["final"]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--paired", action="store_true")
    cli.add_argument(
        "--worker",
        choices=("approve", "queued", "final", "again"),
        help=argparse.SUPPRESS,
    )
    args = cli.parse_args()
    if args.worker:
        wd = Path(sys.stdin.read())
        require(
            wd.parent == Path("/tmp")
            and wd.name.startswith("ow-card-")
            and wd.resolve() == wd
        )
        print(json.dumps(work(wd, args.worker)))
        return
    report = PAIRED if args.paired else REPORT
    if args.measure:
        data = capture(args.paired)
        data["summary"] = {s: summarize(data, s) for s in ("queued", "final", "again")}
        data["fingerprint"] = hashlib.sha256(
            json.dumps(data["fresh"]).encode()
        ).hexdigest()
        report.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    data = json.loads(report.read_bytes())
    print(verify(data))


if __name__ == "__main__":
    main()
