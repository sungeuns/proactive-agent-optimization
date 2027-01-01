"""Staggered lab with measured signal and second reply delays."""

import sys
from unittest.mock import patch

from . import catch_renew_gather_live as lab
from .catch_renew_gather_live import MS, NS, need, sleep_until

BASE = lab.trial
ORIGINAL = lab.query
CHANGE = lab.change


def matrix(rep):
    return [
        (s, f, m)
        for s in ("add", "remove")
        for f in ("html", "json")
        for m in ("early", "patch", "ahead")
    ][:: -1 if rep else 1]


def trial(ctx, desks, pool, scene, fmt, method, rep):
    pauses = {}

    def delay_change(*args):
        record = CHANGE(*args)
        pauses["changed"] = record[1]
        sleep_until(record[1] + 400 * MS)
        record[1] = NS()
        return record

    def delayed(ctx, kind, keys):
        refresh = "initial" in pauses
        if refresh and method == "ahead":
            keys = list(lab.design.CHANGES)
        q, values = ORIGINAL(ctx, kind, keys)
        if refresh:
            need("answered" not in pauses)
            pauses["answered"] = q["end"]
            sleep_until(q["end"] + 50 * MS)
            q["end"] = NS()
        else:
            pauses["initial"] = q["end"]
        return q, values

    with patch.object(lab, "change", delay_change), patch.object(lab, "query", delayed):
        row = BASE(
            ctx, desks, pool, scene, fmt, "early" if method == "ahead" else method, rep
        )
    return {**row, "method": method, "pauses": pauses}


if __name__ == "__main__":
    with patch.object(lab, "trial", trial), patch.object(lab.design, "matrix", matrix):
        lab.main(sys.argv[1])
