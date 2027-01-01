"""Seller-side readback for the lab's single public Korean coupon page.

The host owns its approval log, binds one page and a single coupon to a trusted
current source, and obtains a fresh public response without credentials. Never
use the customer's previous observation as the seller's current source.
No network, credentials, posting, delivery, or automatic corrections here.
"""

from copy import deepcopy
from dataclasses import dataclass

from . import lantern_limit as limit
from .lantern_board import Page
from .lantern_cart import INVALID, integer, need


@dataclass(frozen=True)
class Approval:
    page: Page
    revision: int
    approved: bool
    offer: dict
    marked: bool
    copy: str | None = None


def _expected(page, source, now):
    need(type(source) is Approval and source.page == page)
    need(integer(source.revision) and source.revision > 0 and integer(now))
    need(source.approved is True and type(source.marked) is bool)
    raw = limit.publish(
        source.offer, text=source.copy, marked=source.marked, approved=source.approved
    )
    need(now < source.offer["end"] * 1000)
    return raw


def check(page, *, source, fetch, clock):
    """Return a diagnostic, never an approval. Times are epoch milliseconds.

    A monotonic publisher revision must change on each relevant edit, including
    reversions. For arbitrary copy the host must bind the reviewed sentence to
    the current revision. Compare the entire page before localizing a mismatch.
    """
    try:
        need(type(page) is Page)
        path = page.path()
        first = deepcopy(source())
        start = clock()
        expected = _expected(page, first, start)
        raw = page.body(*fetch(path))
        # WordPress adds a single line terminator to this particular template.
        raw = raw.removesuffix("\n")
        last = source()
        end = clock()
        current = _expected(page, last, end)
        if first != last or current != expected or end < start:
            return "changed"
        if raw == expected:
            return "match"
        got, want = raw.split("\n"), expected.split("\n")
        if len(got) != len(want) or got[:4] != want[:4] or got[5:] != want[5:]:
            return "page"
        p = limit.PARAGRAPH.fullmatch(got[4])
        if not p:
            return "invalid"
        flag, text = p.groups()
        limit._text(text)
        if first.marked and flag is None:
            return "missing"
        tag, sentence = limit.PARAGRAPH.fullmatch(want[4]).groups()
        if tag == flag:
            return "text"
        return "attribute" if text == sentence else "both"
    except (*INVALID, OSError, OverflowError, RecursionError):
        return "invalid"
