"""Public changes for a fixed guest basket. No user data, native browsing or delivery."""

import re
from datetime import datetime, timezone
from html import escape

from .offerwatch_renew_dailywatch import decode, fields, number, require, tag
from .offerwatch_renew_offercheck import encode
from .offerwatch_renew_quotepulse import timestamp

MODES = ("stable", "id", "link", "both")
LIMIT = 4000000000
MAXREV = 2**53 - 1


def checked(frame):
    fields(frame, "channel rev at amount peaks")
    tag(frame["channel"])
    timestamp(frame["at"])
    rev = number(frame["rev"], 1, MAXREV)
    value = number(frame["amount"], 1, LIMIT)
    peaks = frame["peaks"]
    require(type(peaks) is list and len(peaks) <= 64)
    for item in peaks:
        require(type(item) is list and len(item) == 2)
        rev = number(item[0], 1, rev - 1)
        value = number(item[1], value + 1, LIMIT)
    return frame


class History:
    """Retain non-dominated earlier prices, newest first, within one approval scope."""

    def __init__(self, channel, depth=32):
        self.channel = tag(channel)
        self.depth = number(depth, 0, 64)
        self.at = 0
        self.head = None

    def record(self, at, amount):
        require(timestamp(at) > self.at)
        number(amount, 1, LIMIT)
        old = self.head
        self.at = at
        if old and amount == old["amount"]:
            return None
        rev = old["rev"] + 1 if old else 1
        peaks = ([[old["rev"], old["amount"]]] + old["peaks"]) if old else []
        kept = [p for p in peaks if p[1] > amount][: self.depth]
        self.head = checked(
            {
                "channel": self.channel,
                "rev": rev,
                "at": at,
                "amount": amount,
                "peaks": kept,
            }
        )
        return decode(encode(self.head))


def article(row):
    checked(row)
    parts = "".join(f"<li>{i} / {v}</li>" for i, v in row["peaks"])
    return (
        f"<article><h1>{row['channel']}</h1><p>Revision {row['rev']} / {row['at']}</p>"
        f"<p>Basket total {row['amount']} KRW</p><h2>Earlier higher totals</h2><ol>{parts}</ol></article>"
    ).encode("ascii")


def read(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 8192)
    m = re.fullmatch(
        rb"<article><h1>([A-Za-z0-9_.-]+)</h1><p>Revision (\d+) / (\d+)</p><p>Basket total (\d+) KRW</p><h2>Earlier higher totals</h2><ol>(.*)</ol></article>",
        raw,
    )
    require(m)
    row = {
        "channel": m[1].decode(),
        "rev": int(m[2]),
        "at": int(m[3]),
        "amount": int(m[4]),
        "peaks": [
            [int(a), int(b)] for a, b in re.findall(rb"<li>(\d+) / (\d+)</li>", m[5])
        ],
    }
    require(article(row) == raw)
    return row


def link(row, mode):
    require(mode in MODES)
    return (
        "offer-" + str(row["rev"]) if mode in ("link", "both") else "offer"
    ) + ".html"


def atom(base, row, mode="both"):
    checked(row)
    require(
        mode in MODES
        and re.fullmatch(
            r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/(?:[A-Za-z0-9_-]+/)*", base
        )
    )
    channel = row["channel"]
    uri = escape(base, quote=True)
    key = uri + "id/" + channel
    rev = row["rev"]
    current = key + ("/" + str(rev) if mode in ("id", "both") else "")
    t = (
        datetime.fromtimestamp(row["at"] // 1000, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S"
        )
        + f".{row['at'] % 1000:03d}Z"
    )
    title = f"{channel} revision {rev}"
    return (
        f'<feed xmlns="http://www.w3.org/2005/Atom"><id>{key}/feed</id>'
        f'<title>{channel} basket updates</title><updated>{t}</updated><link rel="self" href="{uri}atom.xml"/>'
        "<author><name>OfferWatch local trial</name></author>"
        f"<entry><id>{current}</id><title>{title}</title><updated>{t}</updated>"
        f'<link rel="alternate" href="{uri}{link(row, mode)}"/>'
        f"<summary>Guest total {row['amount']} KRW. Confirm in a fresh basket.</summary></entry></feed>"
    ).encode("ascii")


class Buyer:
    """Only a newly confirmed basket can trigger. Enrollment does not notify."""

    def __init__(self, channel, cap, policy="history"):
        self.channel = tag(channel)
        self.cap = number(cap, 1, LIMIT)
        require(policy in ("current", "history", "every"))
        self.policy = policy
        self.latest = None

    def accept(self, row, confirmed):
        checked(row)
        require(self.channel == row["channel"])
        before = self.latest
        if before:
            if row["rev"] < before["rev"]:
                return "old"
            if row["rev"] == before["rev"]:
                require(before == row)
                return "repeat"
            require(row["at"] > before["at"])
        if number(confirmed, 1, LIMIT) != row["amount"]:
            return "hold"
        self.latest = decode(encode(row))
        if not before:
            return "registered"
        if confirmed > self.cap:
            return "high"
        if before["amount"] > self.cap:
            return "drop"
        if self.policy == "every":
            return "again"
        if self.policy == "history" and any(
            i > before["rev"] and amount > self.cap for i, amount in row["peaks"]
        ):
            return "return"
        return "continuing"
