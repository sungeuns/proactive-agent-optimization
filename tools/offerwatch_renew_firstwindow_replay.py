"""Replay an example locally. Use a fresh temporary watch and a simulated clock."""

import json
import sys
import tempfile
from pathlib import Path

from . import offerwatch_renew_firstwindow as app
from . import offerwatch_renew_firstwindow_signal as signal


def cart(doc, after=0):
    reply = app.summarize(doc, after)
    _, at, price, fee, _ = reply["now"]
    return {
        "shop": "trial",
        "sku": doc["sku"],
        "stock": True,
        "price": price,
        "fee": fee,
        "total": price + fee,
        "quantity": 1,
        "errors": [],
        "currency": "KRW",
        "checked_ms": at * 1000,
        "extensions": {app.EXT: reply},
    }


def replay(doc):
    first = cart(doc | {"rows": doc["rows"][:2]})
    watch = {
        "shop": "trial",
        "sku": doc["sku"],
        "limit": 100000,
        "until": doc["rows"][-1][-1],
        "enabled": True,
    }
    actions = []
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "watch.db"
        actions.append(
            app.transact(
                db, "register", {"watch": watch, "cart": first}, first["checked_ms"]
            )
        )
        data = {"hint": signal.publish(doc)}
        t = doc["rows"][-1][1] * 1000
        plan = signal.receive(db, data, t)
        actions.append(plan)
        share = plan["action"] == "ask_permission"
        if share:
            plan = signal.receive(db, data, t + 5, True)
            actions.append(plan)
        if plan["action"] == "check":
            data2 = data | {
                "cart": cart(doc, int(plan["headers"].get(app.HEADER, "0")))
            }
            result = signal.receive(db, data2, t + 10, share)
            actions.append(result)
            if result["action"] == "candidate":
                receipt = {"seq": result["seq"], "shown_ms": t + 80}
                actions.append(app.transact(db, "shown", receipt, t + 90))
                actions.append(signal.receive(db, data, t + 95))
        actions.append(app.transact(db, "cancel", {}, t + 100))
        actions.append(signal.receive(db, data, t + 105))
    return [x["action"] for x in actions]


def demo():
    hidden = app.sample()
    hidden["rows"][-1][2] = 90000
    twin = app.sample()
    twin["rows"][-1][2] = 90000
    twin["rows"][2][3] = 5000
    app.need(signal.publish(hidden) == signal.publish(twin))
    return {
        "scope": "offline example, simulated consent, clock and receipt",
        "simple": replay(app.sample()),
        "hidden": replay(hidden),
        "twin": replay(twin),
    }


def main():
    if len(sys.argv) == 1 or sys.argv[1:] == ["replay"]:
        print(json.dumps(demo(), indent=2))
    elif sys.argv[1] == "csv":
        from . import offerwatch_renew_firstwindow_csv as records

        del sys.argv[1]
        return records.main()
    elif sys.argv[1] == "drop":
        from . import offerwatch_renew_firstwindow_drop as drop

        del sys.argv[1]
        return drop.main()
    elif sys.argv[1] == "mcp":
        from . import offerwatch_renew_firstwindow_mcp as mcp

        del sys.argv[1]
        return mcp.main()
    elif sys.argv[1] == "signal":
        del sys.argv[1]
        return signal.main()
    else:
        return app.main()


if __name__ == "__main__":
    raise SystemExit(main())
