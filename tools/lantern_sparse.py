"""Local public change lists. Hints may trigger verification, never an alert."""

import json
import re
from dataclasses import asdict, dataclass

PATHS = ("page", "store", "last", "range", "scan")
KEY = r"[a-z][a-z0-9-]{0,23}"
LINE = re.compile(
    rf"<p>매장 ({KEY}) · 기간 ({KEY}) · 순번 ([0-9]{{1,16}}) · 확인 ([0-9]{{1,16}})ms</p>\n<ul>(.*)</ul>"
)
ITEM = re.compile(rf"<li>([0-9]{{1,16}})번 변경 ({KEY})</li>")


def need(ok):
    if not ok:
        raise ValueError("Invalid public change list")


def name(key):
    need(type(key) is str and re.fullmatch(KEY, key))
    return key


def number(value):
    need(type(value) is int and 0 <= value <= 2**53 - 1)
    return value


@dataclass(frozen=True)
class Card:
    store: str
    epoch: str
    head: int
    at: int
    tail: tuple

    def __post_init__(self):
        name(self.store)
        name(self.epoch)
        number(self.at)
        need(type(self.tail) is tuple and len(self.tail) <= min(64, number(self.head)))
        need(bool(self.tail) == bool(self.head))
        for i, pair in enumerate(self.tail, self.head - len(self.tail) + 1):
            need(type(pair) is tuple and len(pair) == 2 and number(pair[0]) == i)
            name(pair[1])

    def render(self, fmt):
        if fmt == "json":
            return json.dumps(asdict(self), separators=(",", ":"))
        need(fmt == "html")
        rows = "".join(f"<li>{n}번 변경 {k}</li>" for n, k in self.tail)
        return f"<p>매장 {self.store} · 기간 {self.epoch} · 순번 {self.head} · 확인 {self.at}ms</p>\n<ul>{rows}</ul>"

    @classmethod
    def read(cls, text, fmt):
        need(type(text) is str and len(text) <= 8192)
        try:
            if fmt == "json":
                doc = json.loads(text)
                need(
                    type(doc) is dict
                    and set(doc) == {"store", "epoch", "at", "head", "tail"}
                )
                need(
                    type(doc["tail"]) is list
                    and all(type(row) is list for row in doc["tail"])
                )
                doc["tail"] = tuple(map(tuple, doc["tail"]))
                card = cls(**doc)
            else:
                match = LINE.fullmatch(text)
                need(match)
                store, epoch, n, at, rows = match.groups()
                card = cls(
                    store,
                    epoch,
                    int(n),
                    int(at),
                    tuple((int(i), key) for i, key in ITEM.findall(rows)),
                )
            # This exercise has exactly one encoding, including whitespace and field order.
            need(card.render(fmt) == text)
            return card
        except (TypeError, ValueError, OverflowError, RecursionError) as exc:
            raise ValueError("Unreadable announcement") from exc


class Publisher:
    """One local writer. After losing history start with a distinct epoch."""

    def __init__(self, store, epoch, capacity=2):
        self.store = name(store)
        self.epoch = name(epoch)
        need(1 <= number(capacity) <= 64)
        self.capacity = capacity
        self.tail = ()
        self.head = 0

    def changed(self, key):
        name(key)
        n = number(self.head + 1)
        self.tail = (*self.tail, (n, key))[-self.capacity :]
        self.head = n

    def issue(self, at):
        return Card(self.store, self.epoch, self.head, at, self.tail)


@dataclass(frozen=True)
class Choice:
    reason: str
    check: bool
    next_card: Card | None


def choose(path, watch, baseline, raw, fmt, *, now, permitted, max_age=2000):
    """The host binds the trusted origin, wall clock, current grant and one watch."""
    need(path in PATHS and fmt in ("json", "html") and type(permitted) is bool)
    name(watch)
    need(type(baseline) is Card and number(now) >= baseline.at)
    number(max_age)
    if not permitted:
        return Choice("revoked", False, None)
    if path == "page":
        return Choice("direct", True, None)
    try:
        current = Card.read(raw, fmt)
    except ValueError:
        return Choice("unavailable", True, None)
    if (
        current.store != baseline.store
        or not baseline.at <= current.at <= now
        or now - current.at > max_age
    ):
        return Choice("stale", True, None)
    if current.epoch != baseline.epoch:
        return Choice("reset", True, current)
    if current.head < baseline.head:
        return Choice("rollback", True, None)
    previous = dict(baseline.tail)
    if any(i in previous and previous[i] != k for i, k in current.tail):
        return Choice("conflict", True, None)
    if current.head == baseline.head:
        return Choice("quiet", False, current)
    if path == "store":
        return Choice("changed", True, current)
    if path == "last":
        return Choice("last", current.tail[-1][1] == watch, current)
    if current.head - len(current.tail) > baseline.head:
        return Choice("gap", True, current)
    match = any(k == watch and n > baseline.head for n, k in current.tail)
    return Choice("match" if match else "other", match, current)


def save(db, slot, expected, card):
    """After a successful check (or proved quiet), advance without losing a racing update."""
    name(slot)
    need(type(card) is Card and (expected is None or type(expected) is Card))
    need(not db.in_transaction and db.isolation_level is not None)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS sparse(slot TEXT PRIMARY KEY,record TEXT)"
        )
        last = db.execute("SELECT record FROM sparse WHERE slot=?", (slot,)).fetchone()
        need(last == (None if expected is None else (expected.render("json"),)))
        if expected:
            need(card.store == expected.store and card.at >= expected.at)
            if card.epoch == expected.epoch:
                need(card.head >= expected.head)
        db.execute(
            "INSERT OR REPLACE INTO sparse VALUES(?,?)", (slot, card.render("json"))
        )


def load(db, slot):
    row = db.execute("SELECT record FROM sparse WHERE slot=?", (name(slot),)).fetchone()
    need(row)
    return Card.read(row[0], "json")
