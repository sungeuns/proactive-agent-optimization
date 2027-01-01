"""Capture two local EventSource consumers with real WP-CLI and guest carts."""

import argparse
import json
import time
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import rejoin_store as lab
from .bounds_store import clock
from .postage_store import worker

PINS = (
    "5fd3383aacc66153dc581796c15ebff1998a0c58c6b53d8dcb7d7d889ae62ab9",
    "abef01d4115b1ec93c2a86d79e0df8da0b3cb3049e0350bb66f1196401143686",
)
OUT = lab.OUT.with_name("rejoin-live.json")
TTL = 3000


def collect():
    with (
        lab.store() as (ask, ids, cli),
        worker(Path(__file__).with_suffix(".cjs")) as call,
    ):
        data = {"versions": ask("versions"), "screen": call("open"), "rows": []}
        for step in range(lab.STEPS):
            if step:
                time.sleep(max(0, (data["rows"][-1]["deadline"] + 5 - clock()) / 1000))
            r = {"step": step}

            def read(numbers, r=r):
                r["begin"] = clock()
                r["deadline"] = r["begin"] + TTL
                return cli(numbers)

            r.update(lab.apply(ask, ids, read, step))
            r.update(call("plan", row=r))
            r["planned"] = clock()
            r["carts"] = lab.carts(ask, ids)
            r["cartMs"] = clock()
            r["screen"] = call("show", row=r)
            r["end"] = clock()
            data["rows"].append(r)
            print(step, r["clients"], r["deadline"] - r["end"], flush=True)
        data["links"] = call("finish")
        data["orders"] = ask("orders")["count"]
        return data


def verify(d):
    slim = {
        "orders": d["orders"],
        "versions": d["versions"],
        "rows": [{k: r[k] for k in ("meter", "html", "carts")} for r in d["rows"]],
    }
    lab.check(slim)
    require(slim == json.loads(lab.OUT.read_bytes()))
    require(d["links"] == ["/", "/offers", "/offers", "/offers"])
    last = 0
    for i, r in enumerate(d["rows"]):
        require(i == r["step"] and r["clients"] == (1 if i in (1, 2) else 2))
        require(r["deadline"] - r["begin"] == TTL)
        s = r["screen"]
        ticks = [last, r["begin"], r["sent"], r["now"], r["planned"], r["cartMs"]]
        for which in ("first", "second", "clear"):
            ticks.extend([s[which]["start"], s[which]["end"]])
        ticks.append(r["end"])
        require(sorted(ticks) == ticks and r["end"] < r["deadline"])
        require(s["second"]["start"] - s["first"]["end"] >= 500)
        last = r["deadline"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", choices=("live", "repeat"))
    ns = p.parse_args()
    for name, pin in zip(("live", "repeat"), PINS, strict=True):
        path = OUT.with_name(f"rejoin-{name}.json")
        if ns.capture:
            if name != ns.capture:
                continue
            require(not path.exists())
            d = collect()
            verify(d)
            with path.open("xb") as f:
                f.write((json.dumps(d, separators=(",", ":")) + "\n").encode())
        raw = path.read_bytes()
        print(path.name, sha256(raw).hexdigest())
        require(ns.capture or sha256(raw).hexdigest() == pin)
        verify(json.loads(raw))


if __name__ == "__main__":
    main()
