"""Isolated merchant dispatch experiment. Switch only before WordPress boots on two private operations."""

import argparse
import json
import secrets
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from tools import bouquet as b
from tools import packing as p
from tools.sale_times import require

from . import packing_fields as field
from . import packing_store as seller

REPORT = field.REPORT.with_name("packing-select.json")


def measure():
    enabled = False
    with (
        tempfile.TemporaryDirectory() as root,
        seller.store(select=lambda: enabled) as (call, change, read, assign),
    ):
        start = int(time.time())
        policy = field.lab.grant(start * 1000, "plain")
        policy.update(times=[start + 6], until=start + 160, lead=15)

        def home(case, client):
            return Path(root).resolve() / (case + "-" + client)

        class Device:
            def __init__(self, origin):
                require(origin == b.c.LAB)
                self.traffic = []
                self.rows = []
                self.request = False

            def __call__(self, path, key=None, payload=None, *, confirm=False):
                nonlocal enabled
                before = b.c.millis()
                active = self.request and (path.endswith("/update-customer") or confirm)
                require(not enabled)
                enabled = active
                try:
                    if path.startswith(b.c.API + "products?"):
                        require(
                            path == b.c.API + "products?" + field.QUERY and not active
                        )
                        data, code, token = read(field.QUERY), 200, None
                        require(all(p.FIELD not in row["extensions"] for row in data))
                    else:
                        cmd = ("rest", "POST" if payload else "GET", path, key, payload)
                        if confirm:
                            nonce = secrets.token_hex(16)
                            code, token, data, echo, seen = call(cmd, nonce)
                            require(echo == nonce and seen == 1)
                        else:
                            code, token, data = call(cmd)
                        require((p.FIELD in data["extensions"]) == active)
                    raw = b.c.compact(data)
                    self.traffic.append([before, b.c.millis(), code, len(raw)])
                    self.rows.append(int(active))
                    return raw, token
                finally:
                    enabled = False

        def again(dev, key):
            return dev(p.sprint.CART, key, confirm=True)

        clients = {"ordinary": b, "packing": p}
        change([[i, None, None, None] for i in field.lab.KEYS])
        for case in field.FEES:
            for client, app in clients.items():
                app.begin(home(case, client), policy)
        field.lab.wait((start + 3) * 1000)
        change([[i, start + 3, start + 155, 97500] for i in field.lab.KEYS])
        field.lab.wait((start + 6) * 1000)
        result = {}
        with patch.object(p.sprint, "again", again):
            for case, fees in field.FEES.items():
                require(assign(fees) == fees)
                result[case] = {}
                for client, app in clients.items():
                    device = Device(policy["origin"])
                    device.request = client == "packing"

                    def connect(origin, dev=device):
                        require(origin == p.c.LAB)
                        return dev

                    out = app.tick(home(case, client), connect)
                    result[case][client] = {
                        "outcome": out["state"],
                        "shown": [a["sku"] for a in out["alerts"]],
                        "body": [x[3] for x in device.traffic],
                        "status": [x[2] for x in device.traffic],
                        "panel": device.rows,
                    }
    return result


def check(data):
    observed = json.loads(field.REPORT.read_bytes())
    field.check(observed)
    require(set(data) == set(field.FEES))
    counts = {"ordinary": 0, "packing": 0}
    for name, case in data.items():
        require(set(case) == set(counts))
        for mode, rec in case.items():
            expected = observed["on"][name][mode]
            bare = observed["off"][name]["ordinary"]
            require(set(rec) == set(expected) | {"panel"})
            require(all(rec[k] == expected[k] for k in ("shown", "outcome", "status")))
            require(
                all(type(n) is int for n in rec["body"] + rec["panel"] + rec["status"])
            )
            if mode == "ordinary":
                require(
                    rec["body"] == bare["body"]
                    and rec["panel"] == [0] * len(rec["body"])
                )
            else:
                mask = [0, 0, 1] if name == "all" else [0, 0, 1, 0, 1]
                require(rec["panel"] == mask)
                require(rec["body"][:2] == bare["body"][:2])
                require(rec["body"][2] == expected["body"][2])
                if name != "all":
                    require(
                        rec["body"][3] == observed["off"]["free"]["ordinary"]["body"][3]
                    )
                    require(rec["body"][4] == expected["body"][4])
                require(len(rec["body"]) == len(mask))
            counts[mode] += sum(rec["body"])
    return counts


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    fresh = cli.parse_args().measure
    data = measure() if fresh else json.loads(REPORT.read_bytes())
    print(check(data))
    if fresh:
        require(REPORT.resolve() == REPORT)
        REPORT.write_bytes(p.c.compact(data) + b"\n")
