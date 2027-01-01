"""Local campaign ledger. The only public output is a validated offer board."""

import contextlib
import csv
import hashlib
import io
import itertools
import json
import os
import secrets
import sqlite3
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_bridge as agent
from tools import offerwatch_catch_bridge_cafe as cafe
from tools import offerwatch_catch_bridge_cli as cli

need = cafe.need


def sample(index):
    """Independent mock exports. No real merchant confirmations."""
    need(index in ("first", "second", "third", "pause", "back"))
    packet = cafe.sample()
    del packet["seller"]["campaigns"]
    serial = ("first", "second", "third", "pause", "back").index(index) + 1
    packet.update(serial=serial, complete=True)
    packet["seller"]["at"] = f"2026-05-02T12:0{serial}:00+09:00"
    benefit = packet["benefits"][0]["benefit"]
    if serial >= 2:
        benefit["benefit_no"] = 4
    if index == "pause":
        benefit["use_benefit"] = "F"
    return packet


def normalize(packet):
    """Project onto allowlisted fields before hashing, saving or inspecting."""
    agent.fields(packet, ("serial", "complete", "seller", "products", "benefits"))
    serial = cafe.number(packet["serial"])
    need(packet["complete"] is True and "campaigns" not in packet["seller"])
    labels = []
    running = {}
    for entry in cafe.rows(packet["benefits"]):
        row = entry["benefit"]
        n = cafe.number(row["benefit_no"])
        key = str(n)
        labels.append({"benefit_no": n, "episode": key})
        running[key] = row["use_benefit"] == "T"
    seller = dict(packet["seller"], campaigns=labels)
    board = agent.validate(
        cafe.convert(
            {
                "seller": seller,
                "products": packet["products"],
                "benefits": packet["benefits"],
            }
        )
    )
    items = cafe.index(seller["items"], "product_no", "sku")
    scope = [
        board["store"],
        seller["shop_no"],
        sorted([n, v] for n, v in items.items()),
    ]
    groups = {}
    for offer in board["offers"]:
        key = offer["episode"]
        g = groups.setdefault(
            key,
            {
                "members": [],
                "start": offer["start"],
                "end": offer["end"],
                "running": running[key],
            },
        )
        g["members"].append(offer["sku"])
    return {"serial": serial, "scope": scope, "groups": groups, "board": board}


def digest(data):
    return hashlib.sha256(agent.encode(data)).hexdigest()


def classify(key, group, state):
    previous, history = state["groups"], state["history"]
    old = previous.get(key)
    before = {
        g["episode"] for g in previous.values() if g["members"] == group["members"]
    }
    options = {"new": None}
    if before:
        options["keep"] = next(iter(before))
    if key in history and not old and history[key]["members"] == group["members"]:
        options["restore"] = history[key]["episode"]
    reasons = []
    if not old:
        if key in history:
            reasons.append("return")
        elif state["serial"] and state["mode"] == "review":
            reasons.append("unseen")
        elif previous and not before:
            reasons.append("regroup")
    else:
        if group["members"] != old["members"]:
            reasons.append("regroup")
        if group["running"] and not old["running"]:
            reasons.append("resume")
        for name in ("start", "end"):
            if group[name] != old[name]:
                reasons.append(name)
    return reasons, options, ("keep" if old else "new")


def plan(state, doc):
    need(doc["serial"] == state["serial"] + 1, "자료 순서나 누락을 확인하세요.")
    need(
        doc["scope"] == state["scope"] and doc["board"]["at"] > state["at"],
        "매장, 상품 목록과 관측 시각을 확인하세요.",
    )
    token = digest([state["revision"], doc])
    rows = []
    for k, g in sorted(doc["groups"].items()):
        why, choices, default = classify(k, g, state)
        rows.append(
            {
                "benefit_no": int(k),
                "skus": g["members"],
                "reasons": why,
                "automatic": None if why else default,
                "choices": list(choices),
            }
        )
    return {"token": token, "serial": doc["serial"], "groups": rows, "decisions": {}}


HEADER = ["store", "shop_no", "benefit_no", "valid_from", "valid_until", "run"]


def intervals(store, shop, raw):
    cafe.code(store)
    cafe.number(shop)
    need(0 < len(raw) <= cafe.MAX_BYTES)
    stream = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    need(next(stream, None) == HEADER)
    records, windows = [], {}
    for line, fields in enumerate(stream):
        need(line < 20000)
        name, branch, key, begin, end, ref = fields
        need(name == store and branch == str(shop))
        need(key.isascii() and key.isdigit() and key == str(cafe.number(int(key))))
        cafe.code(ref)
        start, stop = cafe.epoch(begin), cafe.epoch(end)
        need(start < stop)
        windows.setdefault(key, []).append((start, stop))
        records.append((key, start, stop, ref))
    need(records)
    for ranges in windows.values():
        ranges.sort()
        need(
            all(a[1] <= b[0] for a, b in itertools.pairwise(ranges)),
            "기획표의 적용 시간이 겹칩니다.",
        )
    return records


def audit(store, shop, raw):
    """Report mapping risks in aggregate without printing private plan labels."""
    entries = intervals(store, shop, raw)
    by_key, by_run = {}, {}
    for key, _begin, _end, ref in entries:
        by_key.setdefault(key, set()).add(ref)
        by_run.setdefault(ref, set()).add(key)
    return {
        "rows": len(entries),
        "numbers": len(by_key),
        "runs": len(by_run),
        "reused_numbers": sum(len(s) > 1 for s in by_key.values()),
        "runs_with_multiple_numbers": sum(len(s) > 1 for s in by_run.values()),
    }


def calendar(doc, raw):
    """Join an existing plan with the observation, never with client time."""
    store, shop, _ = doc["scope"]
    active = {}
    for key, start, stop, ref in intervals(store, shop, raw):
        if start <= doc["board"]["at"] < stop and key in doc["groups"]:
            active[key] = digest([store, shop, ref])
    need(
        active.keys() == doc["groups"].keys()
        and len(set(active.values())) == len(active),
        "현재 혜택과 기획표의 일대일 대응을 확인하세요.",
    )
    return active


def assign(state, doc, approval, labels):
    proposal = plan(state, doc)
    decisions = {}
    if approval is not None:
        agent.fields(approval, ("token", "decisions"))
        decisions = approval["decisions"]
        need(
            approval["token"] == proposal["token"]
            and type(decisions) is dict
            and decisions.keys() <= doc["groups"].keys(),
            "다시 검토한 뒤 현재 파일에 맞게 결정하세요.",
        )
    board = doc["board"]
    groups = doc["groups"]
    history = state["history"]
    codes = set()
    for key, g in groups.items():
        why, options, default = classify(key, g, state)
        action = decisions.get(key, None if why else default)
        if labels is not None:
            ref = labels[key]
            code = state["refs"].setdefault(ref, "E" + secrets.token_hex(16))
        else:
            need(
                type(action) is str and action in options,
                "공개 보류. review에서 확인할 행사와 선택지를 살펴보세요.",
            )
            code = options[action] or "E" + secrets.token_hex(16)
        need(code not in codes)
        codes.add(code)
        g["episode"] = code
        history[key] = {"episode": code, "members": g["members"]}
    for row in board["offers"]:
        row["episode"] = groups[row["episode"]]["episode"]
    agent.validate(board)
    state.update(
        groups=groups,
        serial=doc["serial"],
        at=board["at"],
        board=board,
        revision=secrets.token_hex(16),
    )
    return board


def transact(path, op, packet, approval=None, mode=None, schedule=None):
    """Reopening on every call keeps a restart or duplicate import idempotent."""
    need(op in ("open", "review", "publish"))
    if op == "open":
        need(mode in ("review", "native", "calendar") and approval is None)
        need((schedule is not None) == (mode == "calendar"))
    else:
        need(mode is None and (approval is None or op == "publish"))
    doc = normalize(packet)
    need(op != "open" or doc["serial"] == 1)
    labels = None if schedule is None else calendar(doc, schedule)
    need(labels is None or approval is None)
    request = digest([doc, approval, labels])
    path = Path(path)
    need(
        not path.is_symlink()
        and (not path.exists() if op == "open" else path.is_file())
    )
    with contextlib.closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if op == "open":
            db.execute(
                "CREATE TABLE ledger(id INTEGER PRIMARY KEY, body TEXT NOT NULL)"
            )
            state = {
                "mode": mode,
                "scope": doc["scope"],
                "serial": 0,
                "at": 0,
                "revision": secrets.token_hex(16),
                "groups": {},
                "history": {},
                "refs": {},
            }
            # Enrollment establishes the baseline, not an alert to a buyer.
            result = assign(state, doc, None, labels)
        else:
            rec = db.execute("SELECT body FROM ledger WHERE id=1").fetchone()
            need(rec)
            state = json.loads(rec[0])
            need((state["mode"] == "calendar") == (labels is not None))
            if op == "review":
                need(labels is None)
                return plan(state, doc)
            if request == state["request"]:
                return agent.validate(state["board"])
            result = assign(state, doc, approval, labels)
        state["request"] = request
        db.execute("INSERT OR REPLACE INTO ledger VALUES(1,?)", (json.dumps(state),))
        return result


def example():
    with tempfile.TemporaryDirectory() as temp:
        ledger = Path(temp) / "merchant.db"
        watch = Path(temp) / "device.db"
        first = transact(ledger, "open", sample("first"), mode="native")
        cli.start(watch, first, "P1", 100000)
        second = transact(ledger, "publish", sample("second"))
        retry = transact(ledger, "publish", sample("second"))
        need(retry == second)
        event = cli.observe(watch, second)
        checked = second["at"] * 1000 + 100
        quote = {k: second[k] for k in ("store", "currency", "channel")}
        quote.update(
            {
                k: agent.pick(second, "P1")[k]
                for k in ("sku", "active", "price", "end", "episode")
            }
        )
        quote.update(stock=True, fee=0, checked_ms=checked)
        card = agent.step(
            watch,
            "confirm",
            {"ticket": event["ticket"], "quote": quote, "now": checked + 25},
        )
        statuses = [card["status"]]
        for label in ("third", "pause"):
            board = transact(ledger, "publish", sample(label))
            statuses.append(cli.observe(watch, board)["status"])
        review = transact(ledger, "review", sample("back"))
        decision = {"token": review["token"], "decisions": {"4": "keep"}}
        board = transact(ledger, "publish", sample("back"), decision)
        statuses.append(cli.observe(watch, board)["status"])
        return {
            "statuses": statuses,
            "reason": review["groups"][0]["reasons"],
            "sent": False,
        }


def load(path):
    with Path(path).open("rb") as stream:
        return cafe.parse(stream.read(cafe.MAX_BYTES + 1))


def export(path, destination):
    """For a dedicated trusted directory and a single merchant writer."""
    source = Path(path)
    dst = Path(destination)
    need(
        source.is_file()
        and not source.is_symlink()
        and not dst.is_symlink()
        and dst.suffix == ".json"
    )
    with contextlib.closing(sqlite3.connect(source, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        body = db.execute("SELECT body FROM ledger WHERE id=1").fetchone()[0]
        board = agent.validate(json.loads(body)["board"])
        if dst.exists():
            old = cli.source(dst)
            need(
                old == board
                or (
                    old["at"] < board["at"]
                    and agent.context(old) == agent.context(board)
                )
            )
        with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as temp:
            try:
                temp.write(agent.encode(board) + b"\n")
                temp.close()
                os.replace(temp.name, dst)
            finally:
                Path(temp.name).unlink(missing_ok=True)
        return {"at": board["at"], "offers": len(board["offers"])}


def command(args):
    if args in ([], ["demo"]):
        return example()
    if args[0] == "sample" and len(args) == 2:
        return sample(args[1])
    if args[0] == "audit" and len(args) == 4:
        with Path(args[3]).open("rb") as stream:
            return audit(args[1], cli.amount(args[2]), stream.read(cafe.MAX_BYTES + 1))
    if args[0] == "export" and len(args) == 3:
        return export(args[1], args[2])
    if args[0] in ("calendar-open", "calendar-publish") and len(args) == 4:
        op = args[0].split("-")[1]
        with Path(args[3]).open("rb") as file:
            raw = file.read(cafe.MAX_BYTES + 1)
        return transact(
            args[1],
            op,
            load(args[2]),
            mode="calendar" if op == "open" else None,
            schedule=raw,
        )
    if args[0] == "open" and len(args) == 4:
        return transact(args[1], "open", load(args[3]), mode=args[2])
    if args[0] == "review" and len(args) == 3:
        return transact(args[1], "review", load(args[2]))
    if args[0] == "publish" and len(args) in (3, 4):
        answer = None if len(args) == 3 else load(args[3])
        need(len(args) == 3 or type(answer) is dict)
        return transact(args[1], "publish", load(args[2]), answer)
    if args[0] == "decide" and len(args) >= 3:
        proposal = load(args[1])
        choices = {}
        for group in proposal["groups"]:
            choices[str(group["benefit_no"])] = group["choices"]
        decisions = {}
        for choice in args[2:]:
            key, value = choice.split("=")
            need(key not in decisions and value in choices[key])
            decisions[key] = value
        return {"token": proposal["token"], "decisions": decisions}
    need(
        args[0]
        in ("arm", "inspect", "confirm", "cancel", "validate", "compare", "check")
    )
    return cli.command(args)


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "mcp":
            from tools import offerwatch_catch_origin_mcp

            offerwatch_catch_origin_mcp.main(sys.argv[2])
            return
        print(agent.encode(command(sys.argv[1:])).decode())
    except cafe.Invalid as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
    except (
        csv.Error,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        agent.ET.ParseError,
        OverflowError,
        RecursionError,
        OSError,
        sqlite3.Error,
    ):
        print("처리 보류. 입력, 매장 기록과 명령을 확인하세요.", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
