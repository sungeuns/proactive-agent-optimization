"""Local lab adapters for one paragraph in a fixed, pre-approved KRW coupon notice.

An attribute carries the publisher's claim only. It cannot prove the claim
is current or matches the Korean. The host binds one strategy per grant,
pins the origin and obtains a fresh WordPress page on every read.
"""

import re
from copy import deepcopy

from . import lantern_duet as duet
from .lantern_cart import need

_STANDARD = {2: "할인 적용은 최대 2개", 0: "대상 전부 할인"}
PARAGRAPH = re.compile(r'<p(?: data-ow-limit="([02])")?>([^<>]+)</p>')
MODES = ("rules", "model", "hybrid", "marker", "fixed", "live")


def _text(text):
    need(
        type(text) is str
        and 1 <= len(text) <= 160
        and text.strip() == text
        and not any(c in "<>&'\"" or not c.isprintable() for c in text)
    )
    return text


def paragraph(limit, *, text=None, marked=False):
    need(type(limit) is int and limit in _STANDARD and type(marked) is bool)
    line = _STANDARD[limit] if text is None else _text(text)
    attr = f' data-ow-limit="{limit}"' if marked else ""
    return f"<p{attr}>{line}</p>"


def publish(offer, *, text=None, marked=False, approved):
    """Seller renders from a reviewed offer. Free text needs independent review."""
    need(approved is True)
    html = duet.render(offer, "html", public=True)
    cap = offer["limit"]
    return html.replace(paragraph(cap), paragraph(cap, text=text, marked=marked), 1)


def normalize(raw, mode, *, infer=None):
    """Extract a claim only after validating the rest of the fixed template."""
    need(type(raw) is str and len(raw) <= 32768 and mode in MODES)
    lines = raw.split("\n")
    need(len(lines) >= 9)
    matched = PARAGRAPH.fullmatch(lines[4])
    need(matched)
    attr, text = matched.groups()
    _text(text)
    need((attr is not None) == (mode == "marker"))
    lines[4] = paragraph(2)
    duet.parse("\n".join(lines), "html")
    if mode == "marker":
        limit = int(attr)
    elif mode in ("fixed", "live"):
        limit = next((n for n, line in _STANDARD.items() if text == line), None)
    else:
        limit = None
        if mode in ("rules", "hybrid"):
            from .lantern_limit_text import parse_limit

            limit = parse_limit(text)
        if limit is None and mode in ("model", "hybrid"):
            need(callable(infer))
            limit = infer(text)
    lines[4] = paragraph(limit)
    return "\n".join(lines), limit


def adapt(page, mode, fetch, *, infer=None, observe=None):
    """New instance per enrollment or wake. Re-read the raw page after quoting.

    Even when the tag stays unchanged, different text invalidates the quote.
    Do not share the cached normalization across users, grants or wakes.
    """
    need(mode in MODES)
    first = normalized = None
    used = 0

    def read(route):
        nonlocal first, normalized, used
        need(used < 2 and route == page.path())
        used += 1
        response = fetch(route)
        raw = page.body(*response)
        if used == 1:
            first = raw
            normalized, cap = normalize(raw, mode, infer=infer)
            if observe is not None:
                observe(cap)
        need(first == raw and normalized is not None)
        merchant, path, fresh, data = response
        copy = deepcopy(data)
        copy["content"]["rendered"] = normalized
        return merchant, path, fresh, copy

    return read
