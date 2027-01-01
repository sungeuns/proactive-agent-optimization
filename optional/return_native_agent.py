"""One synthetic, persistent grant per isolated observer. No display or network access."""

import json
import re
import secrets
import sqlite3
import sys
import time
from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path

from tools.cart_window import AGE, allowed, evaluate, reserve, within_budget

ARMS = ("saved", "native", "html", "line", "guard")
LABELS = ("행사", "회차", "시작", "마감")
LEAD = 60


def now():
    return time.time_ns() // 1000000


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def epoch(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None or parsed.microsecond:
        raise ValueError("Expected explicit whole seconds")
    return int(parsed.timestamp())


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def visible(window):
    """Controlled plain HTML. Request metadata stays outside the rendered text."""
    values = (
        window["campaign"],
        window["instance"],
        iso(window["from"]),
        iso(window["until"]),
    )
    return (
        "<section>"
        + "".join(
            f"<p>{label} {escape(value)}</p>"
            for label, value in zip(LABELS, values, strict=True)
        )
        + "</section>"
    )


def read_visible(markup):
    parser = Text()
    parser.feed(markup)
    parser.close()
    fields = {}
    for line in parser.parts:
        key, sep, value = line.strip().partition(" ")
        if key not in LABELS or key in fields or not sep or not value:
            raise ValueError("Unknown visible schedule")
        fields[key] = value
    if set(fields) != set(LABELS):
        raise ValueError("Missing visible schedule")
    return dict(
        campaign=fields["행사"],
        instance=fields["회차"],
        **{"from": epoch(fields["시작"]), "until": epoch(fields["마감"])},
    )


def decide(arm, grant, row, at):
    watch = grant["watch"]
    target = at + 1
    if arm in ("saved", "native"):
        if not allowed(watch, at, target):
            return "permission"
        if not within_budget(watch, row):
            return "cart"
        if not at - AGE <= row["request"] <= row["arrival"] <= at:
            return "stale"
        pair = grant["public"] if arm == "saved" else row["public"]
        if not all(pair):
            return "unverified"
        begin, end = map(epoch, pair)
        if begin != watch["start"]:
            return "campaign"
        return "candidate" if target + watch["lead"] <= end else "late"
    if arm == "html" and row.get("window"):
        line = row["window"]
        terms = read_visible(visible(line))
        row = row | {"window": terms | {"read": line["read"], "check": line["check"]}}
    if arm not in ("line", "html", "guard"):
        raise ValueError("Unknown trial arm")
    return evaluate(watch, row, at, target)


def save(db, grant):
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS approval (id INTEGER PRIMARY KEY, data TEXT)"
        )
        db.execute("INSERT OR REPLACE INTO approval VALUES (1,?)", (json.dumps(grant),))


def run(db, op):
    if op == "prepare":
        save(db, json.loads(sys.stdin.readline()))
        return {"saved_ms": now()}
    grant = json.loads(db.execute("SELECT data FROM approval WHERE id=1").fetchone()[0])
    if op == "revoke":
        grant["watch"]["active"] = False
        save(db, grant)
        return {"revoked_ms": now()}
    if op != "wake":
        raise ValueError("Unknown wake")
    token = secrets.token_hex(16)
    print(json.dumps({"ready_ms": now(), "check": token}), flush=True)
    row = json.loads(sys.stdin.readline())
    stamp = now()
    watch = grant["watch"] | {"expected": token}
    grant["watch"] = watch
    decisions = {}
    for arm in ARMS:
        decision = decide(arm, grant, row, stamp // 1000)
        if decision == "candidate":
            key = watch["permission"] + "-" + arm
            if arm in ("guard", "line"):
                decision = reserve(
                    db,
                    watch | {"permission": key},
                    row,
                    stamp // 1000,
                    stamp // 1000 + 1,
                )["status"]
            else:
                with db:
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS decided (permission TEXT PRIMARY KEY)"
                    )
                    if not db.execute(
                        "INSERT OR IGNORE INTO decided VALUES (?)", (key,)
                    ).rowcount:
                        decision = "duplicate"
        decisions[arm] = decision
    return {
        "received_ms": stamp,
        "decisions": decisions,
        "decided_ms": now(),
        "active": watch["active"],
    }


if __name__ == "__main__":
    name = Path(sys.argv[1])
    if not re.fullmatch(r"/tmp/ow-return-[a-z0-9_]+/watch.sqlite", str(name)):
        raise ValueError("Expected the isolated experiment")
    db = sqlite3.connect(name)
    try:
        print(json.dumps(run(db, sys.argv[2])))
    finally:
        db.close()
