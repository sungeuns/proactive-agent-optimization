"""Narrow example seller convention on top of measured price fragments."""

import json
import re
import runpy
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_clock as price
else:
    price = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("price.py"))))

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
PREFIX = '<meta itemprop="identifier" content="'
SUFFIX = '">'


def label(code):
    price.require(type(code) is str and NAME.fullmatch(code))
    return code


def encode(fragment, fmt, event):
    """Called by the merchant with its own stable promotion code."""
    label(event)
    price.parse_price(fragment, fmt)
    if fmt == "html":
        return PREFIX + event + SUFFIX + fragment
    price.require(fmt == "json")
    obj = json.loads(fragment, object_pairs_hook=price.unique)
    obj["identifier"] = event
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def read(text, fmt):
    price.require(type(text) is str and len(text.encode()) <= price.LIMIT + 128)
    if fmt == "html":
        price.require(text.startswith(PREFIX))
        event, marker, fragment = text[len(PREFIX) :].partition(SUFFIX)
        price.require(marker)
    else:
        price.require(fmt == "json")
        obj = json.loads(
            text,
            object_pairs_hook=price.unique,
            parse_constant=lambda _: price.require(False),
        )
        price.require(type(obj) is dict)
        event = obj.pop("identifier", None)
        fragment = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    unit, end = price.parse_price(fragment, fmt)
    price.require(end is not None)
    return {"unit": unit, "until": end, "event": label(event)}
