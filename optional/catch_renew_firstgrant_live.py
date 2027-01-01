"""A live common-board comparison with six isolated browser contexts and local cart models."""

import json
import subprocess
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstgrant_offer as sales

cli, book, need = sales.cli, sales.book, sales.need
db = cli.ledger
first = sales.gap.shipping
watch, table = first.watch, first.cli.tables
ROOT = Path(__file__).resolve().parents[1]
SCREEN = ROOT / "optional/catch_renew_firstgrant_screen.cjs"
ROWS = cli.SAMPLE["requests"]
MODES = ("ends", "html", "json", "html-path", "json-path", "known")
FAULTS = ("cancel-first", "cancel-last", "less-first", "less-last", "fast", "late")


def sources():
    files = [
        Path(__file__),
        SCREEN,
        ROOT / "examples/renew-firstgrant/requests.json",
        ROOT / "research/catch-renew-firstgrant-plan.ko.md",
        ROOT / "research/catch-renew-firstgrant-screen-plan.ko.md",
        *[
            Path(m.__file__)
            for m in (
                sales,
                cli,
                book,
                db,
                cli.core,
                watch,
                table,
                first.cli,
                sales.gap,
                book.feed,
                book.feed.desk,
                first.cli.desk,
            )
        ],
    ]
    return {str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in files}


def items(i):
    a, b, _ = ROWS[i]
    return ["A"] * a + ["B"] * b + ["KIT" + str(i)]


def board(t, deadline):
    initial = first.cli.samples()[0]
    names = ["A", "B"] + ["KIT" + str(i) for i in range(6)]
    prices = [40000, 50000] + [110000 - 40000 * a - 50000 * b for a, b, c in ROWS]
    doc = None
    for j in range(3):
        rows = []
        for i, (name, price) in enumerate(zip(names, prices, strict=True)):
            base = initial[i]
            rows.append(
                base
                | {
                    "sku": name,
                    "prices": base["prices"]
                    | {"price": str(price + int(j == 1 and i >= 2))},
                }
            )
        doc = book.observe(
            doc, rows, 5000, 110000, t + j - 2, "demo", "winter", deadline
        )
    return doc


def trial(folder, display, mode, policy, reverse, fault="none"):
    path = folder / "merchant"
    start = db.now()
    deadline = (start // 1000 + 30) * 1000
    doc = board(start // 1000, deadline // 1000)
    origin = book.cut(doc, 1)
    use_table = mode in ("ends", "html", "html-path")
    end = doc
    if mode == "ends":
        end = origin | {
            "to": 2,
            "frames": origin["frames"] + [[2, doc["frames"][-1][1], 5000, 110000, []]],
        }
    if use_table:
        raw = [table.render(d).encode() for d in (origin, end)]
        base, packet = (table.parse(x.decode()) for x in raw)
    else:
        raw = [book.encode(origin), book.encode(book.packet(doc, 1))]
        base, packet = map(book.decode, raw)
    notice = sales.note(end, use_table) if mode.endswith("-path") else b""
    db.create(path, 5000, 2, 2, deadline)
    quotes = sales.SAMPLE
    tags, rows, omit = sales.quotes(quotes)
    need(not omit and rows == ROWS)
    candidate = []
    joined = []
    for i in range(6):
        client = folder / ("client" + str(i))
        watch.start(client, base, items(i), 110000, "either")
        answer = watch.receive(client, packet)
        if answer["action"] == "check_cart":
            need(answer["reason"] == "discount" and answer["total"] == 110000)
            candidate.append(i)
            if mode == "known" or sales.discover(notice, watch.load(client)["board"]):
                joined.append(i)
    if reverse:
        joined.reverse()
    entry_time = db.now()
    if fault in ("fast", "late"):
        urgent = entry_time + 1800
        if fault == "late":
            time.sleep(1.86)
    else:
        urgent = deadline
    entries = [[tags[i], *rows[i], urgent if i in (2, 3) else deadline] for i in joined]

    def tx(op, body):
        return db.transact(path, op, body)

    request = {"policy": policy, "entries": entries}
    applied = tx("batch", request) if joined else {"results": []}
    if joined:
        need(tx("batch", request)["results"] == applied["results"])

    def action(i, op):
        return tx(op, {"cart": tags[i]})

    def shock():
        if fault.startswith("cancel"):
            return action(2, "withdraw")["grant"]["state"]
        if fault.startswith("less"):
            return tx(
                "revise", {"budget": 5000, "stockA": 1, "stockB": 1, "revision": 0}
            )["revoked"]

    change = None
    if fault.endswith("first"):
        change = shock()
    messages = [None] * 6
    for i in joined:
        result = action(i, "take")
        if result["transition"]:
            need(not action(i, "take")["transition"])
            grant = result["grant"]
            amount = grant["amount"]
            total = sales.gap.price(
                quotes["requests"][i][-1], 110000, 5000, False, amount
            )
            need(
                grant["state"] == "taken"
                and total <= 110000
                and db.now() < grant["expires"]
            )
            messages[i] = {
                "skus": items(i),
                "amount": amount,
                "total": total,
                "until": grant["expires"],
            }
    visible = display(messages)
    if fault.endswith("last"):
        change = shock()
    uses = []
    for i, v in enumerate(visible):
        if v:
            need(v["end"] < messages[i]["until"])
            result = action(i, "use")
            if result["transition"]:
                uses.append(i)
            need(not action(i, "use")["transition"])
    return {
        "mode": mode,
        "policy": policy,
        "reverse": reverse,
        "fault": fault,
        "start": start,
        "deadline": deadline,
        "entry_time": entry_time,
        "sizes": [len(r) for r in raw] + [len(notice)],
        "candidate": candidate,
        "joined": joined,
        "applied": applied,
        "change": change,
        "seen": visible,
        "used": uses,
        "end": tx("report", {})["campaign"],
    }


def run():
    data = {"sources": sources(), "runs": []}
    with subprocess.Popen(
        ["node", SCREEN],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        cwd=ROOT,
    ) as p:
        try:
            data.update(json.loads(p.stdout.readline()))

            def display(m):
                p.stdin.write(json.dumps(m) + "\n")
                p.stdin.flush()
                return json.loads(p.stdout.readline())

            def record(*args):
                with tempfile.TemporaryDirectory() as temp:
                    data["runs"].append(trial(Path(temp), display, *args))

            for reverse in (False, True):
                for m in MODES[::-1] if reverse else MODES:
                    for policy in (
                        cli.core.POLICIES if m.endswith("-path") else ["maximum"]
                    ):
                        record(m, policy, reverse)
            for fault in FAULTS:
                record("json-path", "maximum", False, fault)
            p.stdin.close()
            need(p.wait(timeout=10) == 0)
        finally:
            if p.poll() is None:
                p.terminate()
    need(sources() == data["sources"])
    return data


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
