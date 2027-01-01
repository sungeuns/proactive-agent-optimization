"""Exact, single-item HTTP fixture. Only the two generated templates are supported."""

import hashlib
import re

from .public_time import documents
from .sale_times import ID, Invalid, iso, parse_time, render, require

CANCEL = "할인 예고 취소"


def page(sku, start, typed=False):
    require(isinstance(sku, str) and ID.fullmatch(sku))
    if start is None:
        return f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{CANCEL}</title></head><body><p>{sku} {CANCEL}</p></body></html>'
    hint = {"sku": sku, "validFrom": start}
    html = documents(hint)["notice.html"]
    if typed:
        markup = render(hint, "markup")
        html = html.replace(
            "</article>", markup[markup.index("<script") :] + "</article>"
        )
    return html


def decode(body, sku, typed=False):
    require(isinstance(body, str) and len(body) <= 2048)
    if body == page(sku, None):
        return None
    pattern = (
        r'"validFrom":"([^"]+)"'
        if typed
        else r"할인 시작 예정 · <time [^>]*>([^<]+)</time>"
    )
    matches = re.findall(pattern, body)
    if len(matches) != 1:
        raise Invalid("Expected one public time.")
    when = iso(parse_time(matches[0]))
    require(body == page(sku, when, typed), "Unrecognized or inconsistent notice.")
    return when


def tag(body):
    return '"' + hashlib.sha256(body.encode("utf-8")).hexdigest() + '"'
