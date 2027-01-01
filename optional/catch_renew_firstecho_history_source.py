"""Aggregate missing public price changes without persisting seller or watch rows."""

import hashlib
from pathlib import Path

from . import catch_renew_firstwindow_history_source as source

ROOT = source.ROOT
need = source.need
REDUCER = Path(__file__).with_name("catch_renew_firstecho_history.cpp")
PLAN = ROOT / "research/catch-renew-firstecho-history-plan.ko.md"
PLAN_PIN = "21ca9bf8ff45c055732b17a1c8b0a36052749d88e8c3103bc2ca5501cdf61ae8"
FIELDS = [
    "watches",
    "opportunities",
    "signals",
    "received",
    "echo",
    "echoReceived",
    "due",
    "skipped",
    "publicReads",
    "checks",
    "after",
    "pairs",
    "instant",
    "late",
    "later",
    "wrong",
    "firstDelay",
    "activeDelay",
    "hits",
    "bySignal",
    "byEcho",
    "byRead",
]


def unit():
    cpp = source.translation_unit()
    return (
        cpp[: cpp.index("struct Tree {")]
        + REDUCER.read_text()
        + cpp[cpp.index("struct Source {") :]
    )


def metadata():
    need(source.hour.digest(PLAN) == PLAN_PIN)
    return source.metadata() | {
        "echoPlan": PLAN_PIN,
        "echoTranslationUnit": hashlib.sha256(unit().encode()).hexdigest(),
    }


def parse(text):
    result = {"groups": {}}
    for line in text.splitlines():
        tag, *fields = line.split()
        if tag == "source":
            need(tag not in result)
            result[tag] = dict(
                zip(source.hour.ATTR.split(), map(int, fields), strict=True)
            )
        elif tag == "base":
            need(tag not in result)
            result[tag] = dict(
                zip(
                    ("complete", "first", "opportunities"),
                    map(int, fields),
                    strict=True,
                )
            )
        else:
            need(tag == "trial")
            group, name, *values = fields
            table = result["groups"].setdefault(group, {})
            need(name not in table)
            table[name] = dict(zip(FIELDS, map(int, values), strict=True))
    return result


def rebuild():
    obj = source.rebuild(unit(), parse)
    need(obj == source.metadata() | {"files": obj["files"]})
    return metadata() | {"files": obj["files"]}
