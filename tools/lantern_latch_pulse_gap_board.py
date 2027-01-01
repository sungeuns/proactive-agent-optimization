"""Resume an append-only public file of canonical Gap summaries.

The host establishes the seller, current token and offer completeness. Neither
a token nor the local queue authorizes display. No network or file publication.
"""

import io
import re
import secrets
from typing import NamedTuple

from . import lantern_latch_pulse_gap as gap

p, need = gap.p, gap.need
MAX_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 4096


class Tip(NamedTuple):
    through: int
    offset: int
    count: int
    chain: str

    def token(self):
        return f"{self.through}.{self.offset}.{self.count}.{self.chain}"


START = Tip(0, 0, 0, "0" * 64)


def parse(token):
    need(type(token) is str and len(token) <= 96)
    fields = token.split(".")
    need(len(fields) == 4)
    for part in fields[:3]:
        need(re.fullmatch(r"[1-9][0-9]{0,11}", part))
    gap._hash(fields[3])
    tip = Tip(*(int(part) for part in fields[:3]), fields[3])
    need(tip.offset <= MAX_BYTES and tip.count <= MAX_RECORDS)
    return tip


def _records(raw, tip):
    """Check each individual join before it can be hidden by a later high."""
    need(type(raw) is bytes and len(raw) + tip.offset <= MAX_BYTES)
    previous = None
    with io.BytesIO(raw) as stream:
        while line := stream.readline(gap.MAX_JSON + 2):
            need(line.endswith(b"\n") and tip.count < MAX_RECORDS)
            doc, stamp = gap._unpack(line[:-1])
            need(gap._pack(doc) + b"\n" == line)
            if previous is not None:
                gap._joinable(previous, doc)
            tip = Tip(
                doc["last"][0],
                tip.offset + len(line),
                tip.count + 1,
                p.digest([tip.chain, stamp]),
            )
            previous = doc
            yield doc, tip


def seal(raw):
    """Run on the merchant's complete file, before sending it to a cache."""
    tip = START
    for _, tip in _records(raw, START):
        pass
    need(tip.count)
    return tip.token()


def cursor(path):
    with p.locked(path, gap.ROLE) as state:
        token = state.get("board")
        return {
            "status": "withdrawn" if state.get("closed") else "saved",
            "through": state["through"],
            "token": token,
            "offset": parse(token).offset if token else 0,
            "sent": False,
            "may_display": False,
        }


def _fold(state, raw, saved, target, offset):
    """Locate the saved prefix or an exact enrollment edge, then merge unseen lines."""
    suffix = offset is not None
    if suffix:
        need(type(offset) is int and saved is not None and offset == saved.offset)
    tip = saved if suffix else START
    need(type(raw) is bytes and tip.offset + len(raw) == target.offset)
    matched = suffix
    combined = None
    records = _records(raw, tip)
    for doc, tip in records:
        if not matched:
            if saved is not None:
                if tip.offset < saved.offset:
                    continue
                need(tip == saved and doc["last"] == state["last"])
                matched = True
                continue
            # A late enrollment can start exactly at a shared boundary.
            need(
                doc["series"] == state["series"]
                and doc["identity"] == state["identity"]
            )
            if tip.through <= state["through"]:
                if tip.through == state["through"]:
                    need(
                        doc["last"] == state["last"]
                        and doc["prices"] == state["prices"]
                    )
                    matched = True
                continue
            matched = True
        if combined is None:
            gap._joinable(state, doc)
            combined = doc
        else:
            gap._include(combined["high"], doc["high"])
            combined.update(last=doc["last"], prices=doc["prices"])
    need(matched and tip == target)
    return combined


def sync(path, token, raw, offset=None):
    """Atomically commit the file position and at most one batch of current checks."""
    target = parse(token)
    with p.locked(path, gap.ROLE) as state:
        if state.get("closed"):
            return gap._reply(state, "withdrawn")
        saved = parse(state["board"]) if "board" in state else None
        if saved is None:
            need(
                state["stamp"] is None
                and state["receipt"] is None
                and not state["pending"]
            )
        else:
            need(saved.through == state["through"] and target.offset >= saved.offset)
        doc = _fold(state, raw, saved, target, offset)
        state["board"] = token
        if doc is None:
            need(target.through == state["through"])
            return gap._reply(state, "duplicate" if saved else "saved")
        new = gap._advance(state, doc)
        state.update(
            last=doc["last"],
            through=target.through,
            prices=doc["prices"],
            stamp=p.digest(doc),
            receipt=secrets.token_hex(16) if state["pending"] else None,
        )
        return gap._reply(state, "updated", new)
