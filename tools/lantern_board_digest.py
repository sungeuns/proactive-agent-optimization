"""A complete page of current public notices. No I/O or automatic follow-up."""

import re
from dataclasses import dataclass

from . import lantern_board as b
from .lantern_cart import need

TITLE = re.compile(
    r"<h2>공개 쿠폰 ([1-9][0-9]{0,2})건 · 상품 연결 ([1-9][0-9]{0,2})개</h2>"
)
HEADER = "<h3>공개 쿠폰</h3>"
MAX = 151
LINKS = 450


@dataclass(frozen=True)
class Digest:
    offers: tuple

    def validate(self):
        need(type(self.offers) is tuple and 1 <= len(self.offers) <= MAX)
        by_id, by_sku, codes = {}, {}, set()
        count = 0
        for offer in self.offers:
            need(type(offer) is b.Board)
            offer.validate()
            need(offer.code not in codes and offer.marked is self.offers[0].marked)
            codes.add(offer.code)
            count += len(offer.items)
            need(count <= LINKS)
            for pid, sku in offer.items:
                need(
                    by_id.setdefault(pid, sku) == sku
                    and by_sku.setdefault(sku, pid) == pid
                )
        return count

    def render(self, *, public):
        need(public is True)
        n = self.validate()
        header = f"<h2>공개 쿠폰 {len(self.offers)}건 · 상품 연결 {n}개</h2>"
        result = "\n".join([header, *(o.render(public=True) for o in self.offers)])
        need(len(result) <= 32768)
        return result

    def eligible(self, watch, now, *, marked, permitted):
        """Conservative overlap rule. No code selection among competing offers."""
        self.validate()
        need(self.offers[0].marked is marked)
        matches = [o for o in self.offers if (watch.item, watch.sku) in o.items]
        if len(matches) != 1:
            return None
        return b.find(
            watch,
            matches[0].render(public=True),
            now,
            marked=marked,
            permitted=permitted,
        )


def parse(html):
    need(type(html) is str and len(html) <= 32768)
    parts = html.strip(" \r\n\t").split(HEADER)
    need(2 <= len(parts) <= MAX + 1)
    match = TITLE.fullmatch(parts[0].rstrip(" \r\n\t"))
    need(match and int(match[1]) == len(parts) - 1)
    result = Digest(tuple(b.parse(HEADER + part) for part in parts[1:]))
    need(result.validate() == int(match[2]))
    return result


def change(watch, before, after, now, *, marked, permitted, policy="pair", limit=MAX):
    """Host supplies two fresh complete snapshots of the SAME bound page.

    The limit only models a publisher keeping the first N current entries.
    The enrolled snapshot always remains complete. Validate the full page
    before applying the simulated limit. Never assume absence on read failure.
    """
    try:
        need(permitted is True and type(marked) is bool and policy in ("code", "pair"))
        need(type(limit) is int and 1 <= limit <= MAX)
        previous, latest = parse(before), parse(after)
        need(previous.offers[0].marked is marked)
        candidate = latest.eligible(watch, now, marked=marked, permitted=permitted)
        if not candidate:
            return None
        code = candidate["code"]
        need(any(o.code == code for o in latest.offers[:limit]))
        for offer in previous.offers:
            for pid, sku in offer.items:
                need((pid == watch.item) == (sku == watch.sku))
            if offer.code == code:
                need(policy == "pair" and (watch.item, watch.sku) not in offer.items)
        return candidate
    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
        return None
