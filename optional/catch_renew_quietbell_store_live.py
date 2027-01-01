"""Seven contemporaneous local publishers. No reader preferences or customer records."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_livecross_store_live as shop
from . import catch_renew_quietbell_store_cases as lab

clock = time.monotonic_ns
MS = 1000000


def prepare(home):
    shop.prepare(home)
    php = home / "livecross.php"
    anchor = "if ((int)get_option('livecross_fee')===1)"
    src = php.read_text()
    if src.count(anchor) != 1:
        raise ValueError("unknown fixture")
    php.write_text(src.replace(anchor, "require __DIR__.'/quiet.php';\n" + anchor))
    (home / "quiet.php").write_bytes(
        Path(__file__)
        .with_suffix(".php")
        .with_name("catch_renew_quietbell_store.php")
        .read_bytes()
    )


def until(target):
    remaining = target - clock()
    if remaining > 0:
        time.sleep(remaining / 1e9)


class Publisher:
    def __init__(self, mode):
        self.mode = mode
        self.head = None
        self.version = 0
        self.wake = None
        self.prior = None

    def should_refresh(self, tick, notice, counter, stamp):
        if self.head is None or self.mode == "full":
            return True
        if self.mode == "hooks":
            return notice.get("native", False)
        if self.mode == "guard":
            return tick % 5 == 0 or notice.get("native", False)
        if self.mode == "timer":
            return notice.get("wake", False) or (
                self.wake is not None and stamp >= self.wake
            )
        if self.mode == "fields":
            mark = (counter["fields"]["value"], counter["held"]["value"])
            different = mark != self.fields
            self.fields = mark
            return different
        changed = self.prior != counter["revision"]["value"]
        self.prior = counter["revision"]["value"]
        if self.mode == "journal":
            return changed or (self.wake is not None and stamp >= self.wake)
        if self.mode != "probe":
            raise ValueError("mode")
        held = counter["held"]["value"]
        differs = self.held != held
        self.held = held
        return changed or differs or tick % 5 == 0

    def initialize(self, counter):
        self.fields = (counter["fields"]["value"], counter["held"]["value"])
        self.prior = counter["revision"]["value"]
        self.held = counter["held"]["value"]

    def update(self, answer):
        payload = answer["data"]
        if payload["timer"]:
            delay = payload["timer"]["value"]
            self.wake = None if delay is None else answer["end"] + delay * 1000 * MS
        values = payload["quote"]["value"]
        if self.head == values:
            return None
        self.head = values
        self.version += 1
        return {"revision": self.version, "totals": values}


def run(probe):
    with (
        shop.runtime.store(bytecode=True) as ask,
        ThreadPoolExecutor(max_workers=5) as pool,
    ):

        def call(op, **args):
            begin = clock()
            result = ask("livecross", op=op, **args)
            return {"start": begin, "end": clock(), "data": result}

        version = ask("versions")
        setup = call("setup", reverse=False)
        init = call("publish", units={"OW-Q": 96000, "OW-S": 95999}, flag="plain")
        reservation = call("qb_setup")
        states = {mode: Publisher(mode) for mode in lab.MODES}
        records = []
        epoch = clock()
        for i in (
            [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 16, 17, 18, 21, 22, 24]
            if probe
            else range(lab.COUNT)
        ):
            change = None
            if not probe:
                until(epoch + i * lab.STEP * MS)
            if i in lab.OPS:
                loss = (
                    "all"
                    if i in lab.LOSE_ALL
                    else "signal"
                    if i in lab.LOSE_SIGNAL
                    else "none"
                )
                change = call("qb_change", change=lab.OPS[i], loss=loss)
            if not probe:
                until(epoch + (i * lab.STEP + 700) * MS)
            scan = call("qb_probe")
            cue = change["data"] if change else {}
            now = clock()
            checks = {}
            for mode, publisher in states.items():
                if not i:
                    publisher.initialize(scan["data"])
                if publisher.should_refresh(i, cue, scan["data"], now):
                    checks[mode] = pool.submit(
                        call, "qb_quote", timer=mode in ("timer", "journal")
                    )
            carts = {
                zone + "-" + sku: pool.submit(call, "cart", zone=zone, sku=sku)
                for zone, sku in product(lab.ZONES, lab.CODES)
            }
            observed = {}
            posts = {}
            published = {}
            for mode, task in checks.items():
                observed[mode] = task.result()
                post = states[mode].update(observed[mode])
                if post:
                    posts[mode] = post
                    published[mode] = clock()
            replies = {k: v.result() for k, v in carts.items()}
            records.append(
                {
                    "i": i,
                    "change": change,
                    "probe": scan,
                    "decision": now,
                    "checked": observed,
                    "posts": posts,
                    "published": published,
                    "carts": replies,
                    "end": clock(),
                }
            )
            if change or i % 5 == 0 or len(posts) > 0:
                print(
                    i,
                    lab.OPS.get(i, "-"),
                    cue.get("events", []),
                    scan["data"]["held"]["value"],
                    list(posts),
                    round((clock() - epoch) / 1e9, 2),
                    file=sys.stderr,
                    flush=True,
                )
        end = call("close")
        return {
            "version": version,
            "setup": setup,
            "init": init,
            "reservation": reservation,
            "epoch": epoch,
            "records": records,
            "end": end,
        }


def main():
    if (
        sys.argv[1:] not in (["--probe"], ["--run"])
        or shop.HERE != Path("/lab/optional")
        or Path("/home").exists()
        or Path("/run/user").exists()
        or socket.if_nameindex() != [(1, "lo")]
    ):
        raise ValueError("Requires private shop")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        prepare(home)
        with patch.object(shop.runtime, "HERE", home):
            print(json.dumps(run(sys.argv[1:] == ["--probe"]), separators=(",", ":")))


if __name__ == "__main__":
    main()
