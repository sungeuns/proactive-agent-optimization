"""Offline Signal reference. No device, production parser, database, or live clock."""

import hashlib
import json
import re
from datetime import datetime, timezone
from functools import wraps
from itertools import pairwise

SKU, PEER = "SKU0000", "SKU0001"
SERIES, PROFILE = "Coast", "KR-single-no-extras-v1"
HEADER = "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at"
LOW, ITEM, FEE = (95000, 4000), (98000, 4000), (95000, 7000)
WINDOW, RESERVE, VISIBLE, FRESH = 5000, 3630, 3500, 1600
PERIOD = 300000


def need(ok):
    if not ok:
        raise ValueError("Inconsistent Signal evidence")


def checked(function):
    """Do not echo an untrusted payload when a record fails validation."""

    @wraps(function)
    def audit(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            RecursionError,
            OverflowError,
            OSError,
        ):
            raise ValueError("Inconsistent Signal evidence") from None

    return audit


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    ).encode("ascii")


def exact(actual, expected):
    # Distinguish JSON true, 1 and 1.0, including inside nested objects.
    need(encode(actual) == encode(expected))


def clock(*ts):
    need(all(type(t) is int and 0 < t < 10**13 for t in ts))
    need(all(a <= b for a, b in pairwise(ts)))


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def basket(value, unit, fee, sale, earliest, latest):
    clock(earliest, value["at"], value["end"], latest)
    need(value["end"] < sale)
    exact(
        value,
        {
            "sku": SKU,
            "currency": "KRW",
            "quantity": 1,
            "stock": True,
            "unit": unit,
            "fee": fee,
            "total": unit + fee,
            "at": value["at"],
            "end": value["end"],
            "until": sale,
        },
    )


def view(status, **extra):
    return {
        "status": status,
        "may_display": False,
        "scheduled": False,
        "sent": False,
        **extra,
    }


def markup(unit):
    def price(value):
        return (
            f'<span class="woocommerce-Price-amount amount"><bdi>{value:,}'
            '<span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">'
            "&#8361;</span></bdi></span>"
        )

    return (
        f'<del aria-hidden="true">{price(120000)}</del> '
        '<span class="screen-reader-text">Original price was: 120,000&#8361;.</span>'
        f'<ins aria-hidden="true">{price(unit)}</ins>'
        f'<span class="screen-reader-text">Current price is: {unit:,}&#8361;.</span>'
    )


def identities(initial):
    rows = initial["csv"].splitlines()
    need(len(rows) == 3)
    ids = []
    for row, sku in zip(rows[1:], (SKU, PEER), strict=True):
        match = re.match(sku + r",WC-([1-9][0-9]{0,12}),", row)
        need(match is not None)
        ids.append(int(match[1]))
    need(ids[0] != ids[1] and 10 not in ids)
    return ids


def sources(row, ids, unit, fee):
    """Recreate the complete two-SKU CSV and compare native product and control cart."""
    start, saved, sale, observed, prepared = (
        row[k] for k in ("start", "saved", "sale", "observed", "prepared")
    )
    clock(start, saved, prepared, sale - 1)
    clock(saved // 1000, observed, prepared // 1000)
    need(type(sale) is int and sale % 1000 == 0)
    begin = sale // 1000 - 600
    clock(start // 1000, begin, saved // 1000)
    exact([row["sku"], row["unit"], row["fee"]], [SKU, unit, fee])
    tail = f"KR:::{fee} KRW,in_stock,{stamp(observed)}\n"
    exact(
        row["csv"],
        f"{HEADER}\n"
        f"{SKU},WC-{ids[0]},120000 KRW,{unit} KRW,{stamp(begin)}/{stamp(sale // 1000)},{tail}"
        f"{PEER},WC-{ids[1]},120000 KRW,,,{tail}",
    )
    basket(row["cart"], unit, fee, sale, saved, prepared)
    exact(
        row["product"],
        {
            "id": ids[0],
            "sku": SKU,
            "currency": "KRW",
            "stock": True,
            "minor": 0,
            "regular": "120000",
            "price": str(unit),
            "html": markup(unit),
        },
    )


class Journal:
    """Reconstruct Pages-1 using only the predetermined unit and freight schedule."""

    def __init__(self, initial):
        self.ids = identities(initial)
        self.previous = {}
        self.last = 0
        self.text = b""
        self.metadata = {}

    def save(self, row, pair, *, first=False):
        unit, fee = pair
        fields = {
            "sku",
            "unit",
            "fee",
            "csv",
            "start",
            "saved",
            "sale",
            "observed",
            "prepared",
            "cart",
            "product",
        }
        sources(row, self.ids, unit, fee)
        end = row["observed"]
        if row["saved"] // 1000 != end:
            need(not first and set(row) == fields | {"hold"} and row["hold"] == "clock")
            return row["prepared"]
        fields.update(("posted", "notified", "receipt"))
        clock(row["prepared"], row["posted"], row["notified"])
        if not first:
            fields.add("echo")
            clock(row["notified"] + 200, row["echo"])
        need(set(row) == fields and end > self.last)
        prices = {SKU: unit + fee, PEER: 120000 + fee}
        changes = [
            [key, total]
            for key, total in sorted(prices.items())
            if self.previous.get(key) != total
        ]
        updates = [[end, changes]] if changes else []
        self.text += (
            encode(["OfferWatch-Pages-1", SERIES, self.last, end, updates]) + b"\n"
        )
        self.last, self.previous = end, prices
        sha = hashlib.sha256(self.text).hexdigest()
        exact(
            row["receipt"],
            {
                "bytes": len(self.text),
                "end": end,
                "sha256": sha,
                "status": "posted",
                "units": 2,
            },
        )
        self.metadata[len(self.metadata) + 1] = {
            "end": end,
            "bytes": len(self.text),
            "sha256": sha,
            "saved": row["saved"],
            "sale": row["sale"],
            "unit": unit,
            "fee": fee,
            "total": unit + fee,
        }
        return row["notified"] if first else row["echo"]


@checked
def merchant(doc):
    """Validate a complete hour and return independent metadata by published revision."""
    exact([doc["profile"], doc["period"], doc["workers"]], ["hour", PERIOD, 10])
    exact(doc["before"], {"orders": 0, "sessions": 1})
    exact(doc["after"], doc["before"])
    exact(
        doc["versions"],
        {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "php": "8.5.4",
            "database": "11.8.6",
            "timezone": "Asia/Seoul",
            "db_schema": "11.4.1",
        },
    )
    base = doc["start"]
    need(type(base) is int and base % 1000 == 0)
    rows = doc["waves"]
    need(type(rows) is list and len(rows) == 12)
    journal = Journal(doc["initial"])
    notified = journal.save(doc["initial"], LOW, first=True)
    clock(notified, base)
    for cycle, row in enumerate(rows, 1):
        mode = {4: "drop", 8: "double"}.get(cycle, "normal")
        exact([row["round"], row["start"], row["mode"]], [cycle, base, mode])
        clock(base + 60015, row["rise"]["start"])
        raised = journal.save(row["rise"], ITEM if cycle % 2 else FEE)
        clock(raised, row["drop"]["start"])
        clock(base + 120015, row["drop"]["start"])
        finished = journal.save(row["drop"], LOW)
        clock(finished, base + PERIOD)
        if cycle == 12:
            clock(base + 119915, row["down"], row["drop"]["start"])
            clock(row["down"] + 2000, row["up"], base + PERIOD)
            clock(finished, row["up"])
        else:
            exact([row["down"], row["up"]], [None, None])
        base += PERIOD
    clock(base, doc["finished"])
    exact(doc["journal"], journal.text.decode("ascii"))
    return journal.metadata


# The experiment records exception class names, never network error strings.
_ERRORS = {
    "ValueError",
    "KeyError",
    "TypeError",
    "TimeoutError",
    "OSError",
    "EOFError",
    "OverflowError",
    "RecursionError",
    "IndexError",
    "JSONDecodeError",
    "UnicodeDecodeError",
    "ConnectionRefusedError",
    "ConnectionResetError",
    "BrokenPipeError",
    "ConnectionAbortedError",
    "SSLError",
    "SSLEOFError",
    "SSLCertVerificationError",
    "RemoteDisconnected",
    "HTTPException",
    "BadStatusLine",
    "CannotSendRequest",
    "ResponseNotReady",
    "IncompleteRead",
}


@checked
def checkout(change, meta):
    """Check one device record against its independently reconstructed revision.

    True means a single card returned a positive notification ID. Enrollment
    history, duplicate IDs and observed pixels are verified by the caller.
    Interrupted checkouts do not count as displays.
    """
    rev = change["rev"]
    saved, sale, end = meta["saved"], meta["sale"], meta["end"]
    unit, fee = meta["unit"], meta["fee"]
    received, done = change["received"], change["done"]
    need(type(rev) is int and 1 <= rev <= 25)
    need(type(unit) is type(fee) is int and (unit, fee) in (LOW, ITEM, FEE))
    need(type(end) is int and end == saved // 1000)
    need(type(meta["bytes"]) is int and meta["bytes"] > 0)
    need(re.fullmatch("[0-9a-f]{64}", meta["sha256"]))
    clock(saved, received, done)
    clock(saved + WINDOW, sale)
    exact(
        [change["end"], change["digest"], meta["total"]],
        [end, meta["sha256"], unit + fee],
    )
    fields = {"rev", "received", "digest", "end", "watch", "done"}
    watch = change["watch"]
    status = watch["status"]
    if status != "fetch":
        need(set(change) == fields and status in ("waiting", "armed", "too_late"))
        exact(watch, view(status))
        if status == "too_late":
            need((unit, fee) == LOW and end * 1000 + WINDOW - RESERVE <= done)
        return False

    need((unit, fee) == LOW and rev > 1)
    claimed = watch["claimed_ms"]
    exact(watch, view("fetch", claimed_ms=claimed, end=end))
    clock(received, claimed, change["evidence_at"], done)
    need(claimed < end * 1000 + WINDOW - RESERVE)
    fields.add("evidence_at")

    def interrupted():
        need(set(change) == fields | {"hold"} and change["hold"] in _ERRORS)
        return False

    if "evidence" not in change:
        return interrupted()
    fields.add("evidence")
    evidence = change["evidence"]
    if evidence == {"status": "hold"}:
        need(change.get("hold") == "ValueError")
        return interrupted()
    exact(
        evidence,
        {
            "profile": PROFILE,
            "series": SERIES,
            "saved": saved,
            "sale": sale,
            "sha256": meta["sha256"],
        },
    )
    if "confirm" not in change:
        return interrupted()
    fields.add("confirm")
    limit = min(saved + WINDOW, sale)
    cutoff = limit - RESERVE
    confirm = change["confirm"]
    if confirm["status"] == "late":
        exact(confirm, view("late"))
        need(set(change) == fields and done >= cutoff)
        return False

    fields.add("ask")
    checked = confirm["checked_ms"]
    exact(
        confirm,
        view(
            "checkout", sku=SKU, checked_ms=checked, start_before_ms=cutoff, **evidence
        ),
    )
    clock(change["evidence_at"], checked, change["ask"], done)
    need(checked < cutoff)
    if "basket" not in change:
        return interrupted()
    fields.add("basket")
    cart = change["basket"]
    basket(cart, unit, fee, sale, change["ask"], done)
    if "quote" not in change:
        return interrupted()
    fields.add("quote")
    quote = change["quote"]
    if quote["status"] == "late":
        # A DB commit may spend an approval before the final clock check.
        exact(quote, view("late"))
        need(done >= cutoff)
        if "repeat" not in change:
            return interrupted()
        need(
            set(change) == fields | {"repeat"} and change["repeat"] in ("late", "spent")
        )
        return False

    issued = quote["issued_ms"]
    before = min(cutoff, cart["at"] + FRESH)
    clock(cart["end"], issued, done)
    need(issued < before)
    exact(
        quote,
        view(
            "local_card",
            sku=SKU,
            total=unit + fee,
            currency="KRW",
            issued_ms=issued,
            start_before_ms=before,
            duration_ms=VISIBLE,
            remove_by_ms=limit,
        ),
    )
    if "id" not in change:
        return interrupted()
    fields.add("id")
    identifier = change["id"]
    if identifier is None:
        need(done >= before)
        if "repeat" not in change:
            return interrupted()
    else:
        need(type(identifier) is int and 0 < identifier < 2**32)
    need(set(change) == fields | {"repeat"} and change["repeat"] == "spent")
    return identifier is not None
