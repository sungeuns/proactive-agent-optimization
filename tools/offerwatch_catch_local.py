"""Two separate local roles, one comparable price stream per private file."""

import hashlib
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch as wire
from tools import offerwatch_catch_budget as budget
from tools import offerwatch_catch_fit as fit
from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_preview as preview
from tools import offerwatch_catch_second as second
from tools.offerwatch_catch import decode, encode, label, need, number, price

VERSION = "OfferWatch-Catch-Local-2"
POLICIES = ("instant", "repeat", "bundle", "twice")


def view(status, **details):
    return {"status": status, "sent": False, "may_display": False, **details}


def offer(series, t, tables, policy):
    need(policy in POLICIES)
    if policy == "twice":
        return second.publish(series, t, tables)
    body = wire.publish(series, t, tables, policy != "instant")
    if body and policy == "bundle" and not wire.publish(series, t, tables, False):
        return b""
    return body


def seller(state, op, now, payload):
    if op == "shop":
        series, policy, board = payload
        tables = [board]
    else:
        need(state["role"] == "shop" and op == "update" and state["now"] <= now)
        series, policy = state["series"], state["policy"]
        if state["now"] == now:
            need(encode(payload) == encode(state["tables"][-1]))
            tables = state["tables"]
        elif state["now"] + 1 == now:
            depth = 3 if policy == "twice" else 2
            tables = [*state["tables"][-depth:], payload]
        else:
            # Skipping a slot cannot manufacture an adjacent price drop.
            tables = [payload]
    packet = offer(series, now, tables, policy)
    return {
        "role": "shop",
        "series": series,
        "policy": policy,
        "now": now,
        "tables": tables,
    }, packet


def start(now, config):
    need(type(config) is dict and set(config) == {"series", "sku", "cap", "until"})
    label(config["series"])
    label(config["sku"])
    price(config["cap"])
    number(config["until"], now + 1)
    return {
        "role": "watch",
        "now": now,
        "start": now,
        "seen": now,
        "config": config,
        "last": None,
        "observations": [],
        "pending": None,
    }, view("started")


def conflict():
    return {"role": "watch", "closed": "conflict"}, view("conflict")


def sync(state, now, packet):
    user = state["config"]
    book = second.parse(packet, user["series"], now)
    seq = book.get(user["sku"], [])
    stamp = hashlib.sha256(packet).hexdigest()
    previous = state["last"]
    if previous:
        then, prior = previous
        if then == now:
            if prior != stamp:
                return conflict()
            return state, view("replay")
    # A packet about another product has no information about the watched
    # product. Keep all still-overlapping observations, even across such packets.
    known = {t: total for t, total in state["observations"] if t >= now - 3}
    for slot, total in enumerate(seq, start=now - len(seq) + 1):
        if slot in known and known[slot] != total:
            return conflict()
        known[slot] = total
    result = wire.crossing(seq, now, user["cap"], state["seen"])
    pending = list(result) if result else None
    new = state | {
        "last": [now, stamp],
        "pending": pending,
        "observations": sorted(known.items()),
    }
    return new, view("queued" if pending else "empty")


def recipient(state, op, now, payload):
    need(state["role"] == "watch")
    if op == "withdraw":
        return {"role": "watch", "closed": "withdrawn"}, view("withdrawn")
    need(op in ("sync", "take"))
    if "closed" in state:
        return state, view(state["closed"])
    need(now >= state["now"])
    if now >= state["config"]["until"]:
        return {"role": "watch", "closed": "expired"}, view("expired")
    if now > state["now"]:
        state = state | {"now": now, "pending": None}
    if op == "sync":
        return sync(state, now, payload)
    if state["pending"] is None:
        return state, view("empty")
    entry, total = state["pending"]
    return state | {"seen": entry, "pending": None}, view(
        "review", entry=entry, total=total, sku=state["config"]["sku"], tick=now
    )


def connect(path):
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA secure_delete=ON")
    return db


def handle(path, op, now=None, payload=None):
    """On Linux, use a private directory. Never put seller and device state together."""
    path = Path(path).absolute()
    need(path.resolve() == path)
    if op != "withdraw":
        number(now)
    if op in ("shop", "watch"):
        state, response = (
            start(now, payload) if op == "watch" else seller(None, op, now, payload)
        )
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            file = Path(tmp) / "state.db"
            os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(connect(file)) as db, db:
                db.execute(
                    "CREATE TABLE catch(version TEXT PRIMARY KEY,state BLOB NOT NULL)"
                )
                db.execute("INSERT INTO catch VALUES(?,?)", (VERSION, encode(state)))
            os.link(file, path)
        return response
    info = path.stat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
    )
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM catch WHERE version=? AND length(state)<=?",
            (VERSION, wire.LIMIT * 2),
        ).fetchone()
        need(row and type(row[0]) is bytes)
        old = decode(row[0])
        if op == "update":
            state, response = seller(old, op, now, payload)
        else:
            state, response = recipient(old, op, now, payload)
        if state != old:
            db.execute(
                "UPDATE catch SET state=? WHERE version=?", (encode(state), VERSION)
            )
    return response


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        shop = Path(tmp) / "shop.db"
        watch = Path(tmp) / "agent.db"
        prices = {"BOOK": 120000, "PEN": 88000}
        need(not handle(shop, "shop", 1, ("Store", "bundle", prices)))
        user = {"series": "Store", "sku": "BOOK", "cap": 100000, "until": 6}
        handle(watch, "watch", 1, user)
        lost = handle(shop, "update", 2, prices | {"BOOK": 98000})
        packet = handle(shop, "update", 3, {"BOOK": 99000, "PEN": 87000})
        need(lost and packet)
        need(handle(watch, "sync", 3, packet) == view("queued"))
        need(handle(watch, "sync", 3, packet) == view("replay"))
        result = handle(watch, "take", 3)
        need(result == view("review", entry=2, total=99000, sku="BOOK", tick=3))
        need(handle(watch, "take", 3) == view("empty"))
        handle(watch, "withdraw")
        need(handle(watch, "sync", 3, packet) == view("withdrawn"))
        return result | {"duplicates": 0, "withdrawn": True}


def demo_inbox():
    """A restart after a hidden rise, without sending a notification."""
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        tables = [(1, {"BOOK": 99000}), (2, {"BOOK": 120000}), (3, {"BOOK": 99000})]
        for mode in inbox.client.MODES:
            path = folder / (mode + ".db")
            user = {
                "mode": mode,
                "series": "Store",
                "sku": "BOOK",
                "wait": True,
                "cap": 100000,
                "stop": 6,
            }
            first = inbox.client.publish(mode, "Store", tables[:1])
            final = inbox.client.publish(mode, "Store", tables)
            need(inbox.handle(path, "init", 1, 1, first, user)["status"] == "stored")
            # The receiving process in the shop trial loses this reply.
            inbox.handle(path, "sync", 3, 3, final)
            need(inbox.handle(path, "sync", 3, 3, final)["status"] == "replay")
            ticket = inbox.handle(path, "take", 3, 3)
            need(inbox.handle(path, "take", 3, 3)["status"] == "empty")
            results[mode] = ticket["status"]
            inbox.handle(path, "withdraw")
        return view("compared", reviews=results, duplicates=0)


def compare(series, sku, cap, tables):
    """One local interruption. Start and end receipts, identical clocks and prices."""
    client = inbox.client
    client.name(cap, r"[1-9][0-9]{0,11}")
    need(type(tables) is list and 2 <= len(tables) <= 8)
    preview.publish_table(series, tables)
    start, stop = tables[0][0], tables[-1][0]
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for form in ("html", "json", "table", "run"):
            mode = "run" if form == "table" else form
            path = Path(tmp) / (form + ".db")
            user = {
                "mode": mode,
                "series": series,
                "sku": sku,
                "cap": int(cap),
                "wait": True,
                "stop": stop + 1,
            }
            for index, evidence in enumerate((tables[:1], tables)):
                at = stop if index else start
                if form == "table":
                    wire_data = preview.publish_table(series, evidence)
                    raw = preview.read_table(series, wire_data, at)
                    need(raw == client.publish("run", series, evidence))
                else:
                    wire_data = raw = client.publish(mode, series, evidence)
                inbox.handle(
                    path,
                    "sync" if index else "init",
                    at,
                    at,
                    raw,
                    None if index else user,
                )
            first = preview.peek(path, stop, stop)
            need(first == preview.peek(path, stop, stop))
            need(inbox.handle(path, "take", stop, stop) == first)
            need(inbox.handle(path, "take", stop, stop) == client.view("empty"))
            results[form] = {"bytes": len(wire_data), "review": first}
            inbox.handle(path, "withdraw")
    for a, b in (("html", "json"), ("table", "run")):
        need(results[a]["review"] == results[b]["review"])
    return client.view("compared", forms=results)


def inbox_command(args):
    client = inbox.client
    op, *rest = args
    if op == "peek":
        path, at, now = rest
        for stamp in (at, now):
            client.name(stamp, r"[1-9][0-9]{0,9}")
        return encode(preview.peek(path, int(now), int(at))) + b"\n"
    if op == "normalize":
        series, at = rest
        client.name(at, r"[1-9][0-9]{0,9}")
        return preview.read_table(
            series, sys.stdin.buffer.read(client.LIMIT + 1), int(at)
        )
    if op == "compare" or args[:2] == ["publish", "table"]:
        buf = sys.stdin.buffer.read(8 * client.LIMIT + 1)
        need(len(buf) <= 8 * client.LIMIT)
        tables = client.decode(buf)
        if op == "compare":
            series, sku, cap = rest
            return encode(compare(series, sku, cap, tables)) + b"\n"
        _, series = rest
        return preview.publish_table(series, tables)
    output = inbox.main(args)
    return output if op == "publish" else output + b"\n"


def export_pages(series, start, raw):
    """Turn a complete hourly ledger into one opening and consecutive JSON lines."""
    from tools import offerwatch_catch_pages as pages

    pages.name(start, r"[1-9][0-9]{0,9}")
    first = int(start)
    boards, _ = fit.ledger(raw)
    pages.positive(first + 3600 * (len(boards) - 1))
    if any(sku.upper() != sku for board in boards for sku in board):
        raise fit.LedgerError(
            "상품 코드에는 영문 대문자, 숫자와 . _ - 만 사용할 수 있습니다."
        )
    seq = [[first + i * 3600, board] for i, board in enumerate(boards)]
    return b"".join(
        pages.publish(series, seq[max(0, i - 1) : i + 1]) + b"\n"
        for i in range(len(seq))
    )


def main(args):
    if args[:1] == ["follow"]:
        from tools.offerwatch_catch_follow import command

        return command(args[1:])
    if args[:2] == ["pages", "export"]:
        _, _, series, start = args
        return export_pages(series, start, sys.stdin.buffer.read(fit.LIMIT + 1))
    if args[:1] == ["pages"]:
        from tools.offerwatch_catch_pages import command

        return command(args[1:])
    if args[:1] == ["spacing"]:
        from tools.offerwatch_catch_spacing import command

        return command(args[1:])
    if args[:1] == ["carry"]:
        from tools.offerwatch_catch_carry import command

        return command(args[1:])
    if args[:1] == ["wire"]:
        from tools.offerwatch_catch_wire import command

        return command(args[1:])
    if args[:1] == ["inbox"]:
        if args == ["inbox", "demo"]:
            return encode(demo_inbox()) + b"\n"
        return inbox_command(args[1:])
    if args == ["demo"]:
        return encode(demo()) + b"\n"
    if args[:1] in (["timers"], ["timing"]):
        _, ms = args
        report = budget.from_csv(sys.stdin.buffer.read(fit.LIMIT + 1), fit.decimal(ms))
        if args[0] == "timing":
            return describe_timers(report).encode("utf-8")
        return encode(report) + b"\n"
    if args[:1] in (["fit"], ["explain"]):
        _, limit, *missed = args
        raw = sys.stdin.buffer.read(fit.LIMIT + 1)
        amount, off = fit.decimal(limit), list(map(fit.decimal, missed))
        if args[0] == "explain":
            return fit.explain(raw, amount, off, offer).encode("utf-8")
        return encode(fit.evaluate(raw, amount, off, offer)) + b"\n"
    op, path, *args = args
    data = None
    now = None
    if op == "withdraw":
        need(not args)
    else:
        slot, *rest = args
        need(
            slot.isascii()
            and slot.isdecimal()
            and len(slot) <= 10
            and str(int(slot)) == slot
        )
        now = int(slot)
        if op == "shop":
            series, policy = rest
        else:
            need(not rest and op in ("update", "watch", "sync", "take"))
        if op != "take":
            raw = sys.stdin.buffer.read(wire.LIMIT + 1)
            need(0 < len(raw) <= wire.LIMIT)
            data = raw if op == "sync" else decode(raw)
            if op == "shop":
                data = (series, policy, data)
    result = handle(path, op, now, data)
    return result if type(result) is bytes else encode(result) + b"\n"


def describe_timers(report):
    deadline = report["deadline_ms"]
    n = report["test"]
    lines = [
        f"기한 {deadline:,}ms · 앞 {report['train']:,}건에서 방식 선택 · 뒤 {n:,}건에서 평가",
        f"모든 경로에서 기한 내 전체 회신을 확인하지 못한 경우 {report['common_misses']:,}건",
    ]
    for key, item in report["policies"].items():
        group, k = key.split("_")
        label = (
            f"동시 {k}개" if group == "parallel" else f"평균 상한 {int(k) / 10:.1f}회"
        )
        starts = sorted(
            (t, name) for name, t in zip("ABC", item["start_quarters"]) if t is not None
        )
        route = " + ".join(
            f"{name} {t * deadline // 4}ms"
            if not (t * deadline) % 4
            else f"{name} {t * deadline / 4:.2f}ms"
            for t, name in starts
        )
        warning = " · 상한 초과" if item.get("within_budget") is False else ""
        lines.append(
            f"{label} · {route} · 미확인 {item['test_misses']:,}건 · "
            f"총 시도 {item['test_attempts']:,}회 · 건당 {item['test_attempts'] / n:.3f}회{warning}"
        )
    lines.append(
        "시간은 최초 시도 기준입니다. 먼저 회신이 오면 이후 시도는 생략합니다."
    )
    lines.append(
        "지연 후에도 같은 시간이 걸린다고 가정한 비교입니다. 실제 전송이나 표시를 하지 않습니다."
    )
    return "\n".join(lines) + "\n"


def run():
    try:
        sys.stdout.buffer.write(main(sys.argv[1:]))
    except fit.LedgerError as error:
        print(f"hold · {error}", file=sys.stderr)
        raise SystemExit(2) from None
    except (
        ValueError,
        OSError,
        sqlite3.Error,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
