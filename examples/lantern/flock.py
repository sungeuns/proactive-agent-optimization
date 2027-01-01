"""Run locally with Python. Four alternatives, one goal, no account or real cart."""

import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from examples.lantern.cart import store_cart
from tools import lantern_flock as agent
from tools import lantern_islands as islands
from tools import lantern_islands_index as index
from tools.lantern_board_digest import Digest


def exercise():
    options = tuple(replace(RULE, item=25 + i, sku=f"BEAM-{17 + i}") for i in range(4))
    plan = agent.Plan(PAGE, options, True, 3)
    rows = tuple((w.item, w.sku) for w in options)

    def body(items):
        return Digest((replace(SALE, items=items),)).render(public=True)

    # B was eligible at enrollment. A is newly eligible but too expensive.
    html = body(rows[1:2])
    now = NOW
    calls = []
    pages = []

    def fetch(path):
        pages.append(path)
        return snapshot(html)

    def quote(w, code):
        calls.append(w.sku)
        data = store_cart(1000 if w == options[0] else 0)
        data["items"][0].update(id=w.item, sku=w.sku)
        data["coupons"][0]["code"] = code
        return w.merchant, True, data

    opts = {
        "permitted": lambda candidate: candidate == plan,
        "clock": lambda: now,
        "fetch": fetch,
    }
    with TemporaryDirectory() as folder:
        path = Path(folder) / "private.db"
        with closing(sqlite3.connect(path)) as db:
            agent.enroll(db, plan, **opts)
        events = []
        for html in (islands.WARNING + body(rows[2:]), body(rows), body(rows)):
            now += 1000
            with closing(sqlite3.connect(path)) as db:
                events.append(agent.wake(db, plan, **opts, read_cart=quote))
        [(state, payload)] = [e for e in events if e[0] == "ready"]
        if (
            state != "ready"
            or payload["sku"] != "BEAM-19"
            or calls != ["BEAM-17", "BEAM-19"]
        ):
            raise RuntimeError("Wrong ranked result")
    return {
        "synthetic": True,
        "events": events,
        "pagesIncludingEnrollment": len(pages),
        "cartSkus": calls,
        "externalDeliveries": 0,
    }


def individual_control():
    """Illustrate why closing an iterator cannot end other independent watches."""
    from contextlib import ExitStack

    options = tuple(replace(RULE, item=25 + i, sku=f"BEAM-{17 + i}") for i in range(2))

    def body(items):
        return snapshot(Digest((replace(SALE, items=items),)).render(public=True))

    def fetch(_):
        return body(tuple((w.item, w.sku) for w in options))

    def guest(w, code):
        data = store_cart()
        data["items"][0].update(id=w.item, sku=w.sku)
        data["coupons"][0]["code"] = code
        return w.merchant, True, data

    events = []
    with ExitStack() as stack:
        entries = []
        for w in options:
            db = stack.enter_context(closing(sqlite3.connect(":memory:")))
            islands.enroll(
                db,
                w,
                PAGE,
                clock=lambda: NOW,
                marked=True,
                permitted=lambda *a, **kw: True,
                fetch=lambda _: body(SALE.items[:1]),
            )
            entries.append((db, w))
        for _ in range(2):
            with closing(
                index.wake_many(
                    tuple(entries),
                    PAGE,
                    clock=lambda: NOW + 500,
                    permitted=lambda *a, **kw: True,
                    fetch=fetch,
                    read_cart=guest,
                )
            ) as values:
                for status, payload in values:
                    if status == "ready":
                        events.append(payload["sku"])
                        break
    return events


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit("No external input.")
    print(
        json.dumps(
            {**exercise(), "independentWatchControl": individual_control()},
            indent=2,
            ensure_ascii=False,
        )
    )
