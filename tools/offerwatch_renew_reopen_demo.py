"""Local process restart. No screen, checkout or network."""

import sys
import tempfile
import time
from pathlib import Path

from tools import offerwatch_renew_reopen as app
from tools.offerwatch_renew_runner_host import Receiver

w, need = app.w, app.need


def demo():
    key = ["PocketLab", "CL-101", "63122"]
    t = w.now()
    rows = [
        [i, t - 4000 + 1000 * i, unit, 4000, True, t + 20000]
        for i, unit in enumerate([95000, 100000, 96000], 1)
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        db = root / "agent.db"
        w.start(db, app.r.csv(key, rows[:1]), 100000, True)
        with Receiver(sys.argv[0], db) as agent:
            t = w.now()
            rows[-1][-1] = t + 230
            v = agent.request("defer", docs=app.page(key, rows, "marked"))
            need(v["status"] == "wait" and agent.request("read") == w.EMPTY)
        with Receiver(sys.argv[0], db) as agent:
            time.sleep(max(0, (v["at"] - w.now()) / 1000))
            need(agent.request("due")["status"] == "due")
            t = w.now()
            rows.append([4, t, 96000, 4000, True, t + 20000])
            q = agent.request("refresh", docs=app.page(key, rows, "html"))
            need(q["status"] == "ask")
            cart = {
                "scope": key,
                "ticket": q["ticket"],
                "revision": 4,
                "unit": 96000,
                "fee": 4000,
                "checked": w.now(),
                "available": True,
                "until": t + 20000,
            }
            msg = agent.request("quote", cart=cart)
            need(
                msg["status"] == "ready"
                and msg["revision"] == 4
                and msg["total"] == 100000
            )
            need(
                agent.request("revoke")["status"] == "revoked"
                and agent.request("read") == w.EMPTY
            )
            return {
                "expired": 3,
                "restarted": True,
                "renewal": 4,
                "cart": "simulated",
                "total": msg["total"],
                "candidate": "ready",
                "alerts": 0,
                "orders": 0,
            }
