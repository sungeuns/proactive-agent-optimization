"""Offline single-period merchant preflight. All inputs refer to public offers."""

import re

from tools.lantern_sparse import Card, Publisher, name, need

FIELDS = "offer,units,discount_krw,shipping_krw,active"


def snapshot(text):
    """An explicit row per approved public bundle, including withdrawals."""
    need(type(text) is str and len(text) <= 120000)
    lines = (
        text.removeprefix("\ufeff").replace("\r\n", "\n").removesuffix("\n").split("\n")
    )
    need(lines[0] == FIELDS and 1 <= len(lines) - 1 <= 2000)
    data = {}
    for line in lines[1:]:
        key, units, discount, fee, live = line.split(",")
        name(key)
        need(key not in data and live in ("0", "1"))
        need(units == "all" or re.fullmatch(r"[1-9][0-9]{0,2}", units))
        for amount in (discount, fee):
            need(re.fullmatch(r"0|[1-9][0-9]{0,8}", amount))
        data[key] = (units, int(discount), int(fee), live == "1")
    return data


def reconcile(previous, current, events, *, baseline, at, capacity):
    """Compare two complete observations. Intervening windows require an event log."""
    need(type(baseline) is Card and type(at) is int and at > baseline.at)
    need(type(events) is list and len(events) <= 10000)
    old, fresh = snapshot(previous), snapshot(current)
    need(old.keys() == fresh.keys())
    pub = Publisher(baseline.store, baseline.epoch, capacity)
    pub.head = baseline.head
    pub.tail = baseline.tail[-capacity:]
    for key in events:
        need(name(key) in old)
        pub.changed(key)
    received = pub.issue(at)
    changes = {key for key in old if old[key] != fresh[key]}
    repairs = sorted(changes.difference(events))
    for key in repairs:
        pub.changed(key)
    return received, pub.issue(at), repairs
