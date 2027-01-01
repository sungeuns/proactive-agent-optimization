"""Reopen the same temporary watch between operations using a fixed example clock."""

import json
import tempfile
from pathlib import Path

if __package__:
    from . import offerwatch_renew_firstagain as app
elif __file__.endswith("offerwatch_renew_firstagain_replay.py"):
    import offerwatch_renew_firstagain as app
else:
    import Again as app


def demo():
    watch, first, last = app.sample()
    t = last["checked_ms"]
    out = []
    with tempfile.TemporaryDirectory() as temp:
        db = Path(temp) / "one.sqlite"
        for op, at, data in [
            ("register", first["checked_ms"], {"watch": watch, "cart": first}),
            ("check", t + 10, {"cart": last}),
            ("shown", t + 70, {"seq": 3, "shown_ms": t + 60}),
            ("check", t + 100, {"cart": last}),
            ("cancel", t + 150, {}),
            ("check", t + 190, {"cart": last}),
        ]:
            out.append(app.transact(db, op, data, at))
    return {"scope": "Simulated display confirmation, example clock", "actions": out}


if __name__ == "__main__":
    print(json.dumps(demo(), indent=2))
