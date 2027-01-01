"""Bridge a synthetic disposable store's header into the local stdio exercise."""

import json
import sys

from examples.lantern.merchant import serve
from tools.sale_times import require, unique

from . import lantern_timing as t


def store(*, release_before=None):
    with t.shop() as (ask, cfg, _items):
        t.start(ask, 2)
        require(t.request(ask, "hold", index=0)["ok"])

        reads = 0
        held = True

        def fetch(check):
            nonlocal reads, held
            reads += 1
            if reads == release_before:
                require(t.request(ask, "release", index=0)["held"] == 0)
                held = False
            r = ask(
                "timing",
                op="read",
                uri=t.lt.WEB + check,
                config=cfg,
                timing=t.consent(cfg),
            )
            if r["status"] != 200 or not r["json"] or r["cache"] != "private, no-store":
                return None
            value = json.loads(r["json"], object_pairs_hook=unique)
            require(r["body"]["check"] == value["check"] == check)
            require(
                value["read"] == r["body"]["read"]
                and value["until"] <= r["body"]["until"]
            )
            return value

        try:
            serve(fetch)
        finally:
            if held:
                require(t.request(ask, "release", index=0)["held"] == 0)
            require(ask("lantern", op="orders") == {"orders": 0})


if __name__ == "__main__":
    if sys.argv[1:] != ["--lab"]:
        sys.exit("Use --lab in an isolated test environment")
    store()
