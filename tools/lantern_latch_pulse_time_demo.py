"""Rehearse a local seller and one consenting agent with a simulated clock."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_time as sales


def samples():
    head = "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
    day = "2026-12-01T"
    base = day + "09:00:00+09:00"
    at = day + "10:00:00+09:00"
    initial = head
    final = head
    for sku, price, hour in (("COFFEE", 95000, 11), ("BOOK", 94000, 18)):
        initial += f"{sku},120000 KRW,,,KR:::4000 KRW,in_stock,{base}\n"
        period = f"{at}/{day}{hour}:00:00+09:00"
        final += f"{sku},120000 KRW,{price} KRW,{period},KR:::4000 KRW,in_stock,{at}\n"
    return initial.encode(), final.encode()


def demo():
    with tempfile.TemporaryDirectory() as folder:
        seller = Path(folder) / "shop.db"
        agent = Path(folder) / "private.db"
        first, last = samples()
        board = p.publish(seller, "Cafe", first)
        p.enroll(agent, "Cafe", {"BOOK": 100000, "COFFEE": 100000}, board, 1)
        change = p.publish(seller, "Cafe", last)
        doc = sales.notice(seller, last)
        # This in-process fixture controls the seller. In a real host the latest
        # revision and digest must come from an authenticated source.
        stamp = p.digest(doc)
        work = p.sync(agent, change, 2)
        now = p.importer.timestamp("2026-12-01T12:00:00+09:00")
        checked = []
        shown = []

        def quotes(keys):
            out = {}
            for key in keys:
                checked.append(key)
                price = {"BOOK": 94000, "COFFEE": 95000}[key]
                out[key] = {
                    "sku": key,
                    "currency": "KRW",
                    "unit": price,
                    "fee": 4000,
                    "stock": True,
                    "quantity": 1,
                    "total": price + 4000,
                    "at": now,
                    "end": now,
                    "until": doc["ends"][key],
                }
            return out

        def collect(items, limit):
            p.need(now < limit)
            shown.extend(items)
            return True

        def view():
            return sales.visit(
                agent,
                doc,
                stamp=stamp,
                allowed=lambda: True,
                carts=quotes,
                emit=collect,
            )

        with patch.object(p.f, "now", return_value=now):
            result = view()
            retry = view()
        return {
            "candidates": sorted(work["pending"]),
            "checked": checked,
            "simulated": shown,
            "status": result["status"],
            "retry": retry["status"],
            "sent": False,
            "may_display": False,
        }
