"""Sequential public amount changes for in-stock anchors. Use a full history to recover gaps."""

import base64
import json
import re
from hashlib import sha256

from . import offerwatch_renew_firststock_public as public

need, number = public.need, public.number


def encode(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def identity(doc, through=None):
    # Only price + availability decisions are carried by this stream. Private
    # carts must check the individual components of the current quote.
    seq = doc["edition"][0] if through is None else through
    runs = [[h["sku"], [e for e in h["events"] if e[0] <= seq]] for h in doc["items"]]
    digest = sha256(encode([doc["shop"], doc["lane"], seq, runs]).encode()).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def packet(before, after):
    """One seller, immutable SKU order, shared deadline, contiguous editions."""
    for doc in (before, after):
        need(doc == public.catalog_page(doc["shop"], doc["items"]))
    old, new = before["items"], after["items"]
    names = [h["sku"] for h in old]
    need(before["shop"] == after["shop"] and [h["sku"] for h in new] == names)
    seq, t = after["edition"]
    need(seq == before["edition"][0] + 1 and t >= before["edition"][1])
    end = new[0]["now"][4]
    edits = []
    for i, (a, b) in enumerate(zip(old, new, strict=True)):
        need(
            b["now"][4] == end and a["events"] == [r for r in b["events"] if r[0] < seq]
        )
        current = public.amount(b["now"])
        if current == public.amount(a["now"]):
            continue
        change = [i, current]
        if current is not None:
            for _, state, _ in reversed(a["events"]):
                if state == "out":
                    change.append(1)
                    break
                if state == "in":
                    break
        edits.append(change)
    return encode([identity(before), identity(after), seq, t, end, edits])


class Reader:
    """A private interest anchored while the product was for sale. No cart access."""

    def __init__(self, raw):
        shop, version, items = public.parse(raw, "json")
        self.shop = shop
        self.names = list(items)
        self.token = identity(public.catalog.single.loads(raw))
        self.enrolled = {}
        self.seq, self.at = version
        self.amounts = [public.amount(h["now"]) for h in items.values()]
        self.deadlines = [h["now"][4] for h in items.values()]
        self.highs = [h["above"] for h in items.values()]
        self.back = [h["lastOut"] for h in items.values()]

    def enroll(self, slot):
        number(slot, len(self.names), 0)
        need(self.amounts[slot] is not None)
        key = f"{self.token}-{slot}"
        self.enrolled[key] = [slot, self.seq, self.at, self.amounts[slot]]
        return key

    def restore(self, raw):
        nxt = Reader(raw)
        need(nxt.seq > self.seq and nxt.at >= self.at)
        need(identity(public.catalog.single.loads(raw), self.seq) == self.token)
        nxt.enrolled = self.enrolled
        self.__dict__.update(vars(nxt))

    def apply(self, raw):
        need(type(raw) is str and len(raw) <= 65536)
        packet = public.catalog.single.loads(raw)
        need(type(packet) is list and len(packet) == 6)
        token, next_token, seq, t, end, edits = packet
        need(
            type(next_token) is str
            and re.fullmatch("[A-Za-z0-9_-]{43}=", next_token)
            and base64.urlsafe_b64encode(base64.urlsafe_b64decode(next_token)).decode(
                "ascii"
            )
            == next_token
            and token != next_token
        )
        need(token == self.token and number(seq, 129) == self.seq + 1)
        need(self.at <= number(t, 4102444801) < number(end, 4102444801))
        need(type(edits) is list and len(edits) <= len(self.names))
        last = -1
        for change in edits:
            need(type(change) is list and len(change) in (2, 3))
            i, value = change[:2]
            need(last < number(i, len(self.names), 0) and value != self.amounts[i])
            if value is not None:
                number(value, 2 * 10**9)
            if len(change) == 3:
                need(
                    number(change[2], 2) == 1
                    and value is not None
                    and self.amounts[i] is None
                )
            last = i
        # No updates before the entire page is accepted.
        for change in edits:
            i, v = change[:2]
            self.amounts[i] = v
            if v is not None:
                peaks = self.highs[i]
                while peaks and peaks[-1][1] <= v:
                    peaks.pop()
                peaks.append([seq, v])
                if len(change) == 3:
                    self.back[i] = seq
        self.token = next_token
        self.seq, self.at = seq, t
        self.deadlines = [end] * len(self.names)

    def candidate(self, slot, anchor, limit, intent, now_ms):
        """Return a reason for a private read only. The host retains the original anchor."""
        number(slot, len(self.names), 0)
        number(limit, 2 * 10**9)
        need(
            type(anchor) is str and anchor in self.enrolled and intent in public.INTENT
        )
        saved, seq, at, amount = self.enrolled[anchor]
        need(
            saved == slot
            and seq < self.seq
            and at <= self.at
            and self.at * 1000 <= number(now_ms, 10**13)
        )
        v = self.amounts[slot]
        if v is None or v > limit or self.deadlines[slot] * 1000 <= now_ms:
            return None
        high = amount > limit or any(i > seq and p > limit for i, p in self.highs[slot])
        return public.reason(high, self.back[slot] > seq, intent)
