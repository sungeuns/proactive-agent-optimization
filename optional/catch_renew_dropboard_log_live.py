"""Serial clone only. All direct notifications are deliberately ignored."""

import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

from . import catch_renew_clerk_live as lab
from .catch_renew_dropboard_woo_live import HERE, TOOL, day, parse

LOG = TOOL.with_name("offerwatch_renew_dropboard_log.php")
STEPS = ["timer", "C105", "timer", "D100", "D120", "timer", "D120", "Z105"]


def now():
    return time.time_ns() // 1000000


def run(home):
    with lab.store(home) as (ask, call):
        source = (HERE / "catch_renew_dropboard_woo_lab.php").read_text()
        hook = "$signals=[];"
        if source.count(hook) != 1:
            raise ValueError
        add = """require_once '/lab/tools/offerwatch_renew_dropboard_log.php';
        OfferWatchDropLog::observe($input['day']);
        """
        (home / "clerk.php").write_text(source.replace(hook, add + hook))
        doc = {
            "versions": ask("versions"),
            "ids": ask("clerk", op="setup"),
            "visits": [],
        }
        fast = late = 0
        for i, step in enumerate(STEPS):

            def read(*args, index=i):
                begin = now()
                p = call("eval-file", *args, day(index))
                if p.returncode:
                    raise RuntimeError(p.stderr[-500:])
                return {
                    "begin": begin,
                    "end": now(),
                    "value": json.loads(p.stdout)
                    if args[0] == LOG
                    else p.stdout.decode(),
                }

            row = {"step": step}
            if step == "timer":
                row["direct"] = read(TOOL, "read")
                row["slow"] = read(LOG, "poll", str(late))
                late = row["slow"]["value"]["next"]
            else:
                row["edit"] = ask("clerk", op="edit", day=day(i), **parse(step))
            row["fast"] = read(LOG, "poll", str(fast))
            if step == "D100":
                row["retry"] = read(LOG, "poll", str(fast))
            fast = row["fast"]["value"]["next"]
            row["carts"] = {
                sku: ask("clerk", op="cart", sku=sku) for sku in ("OW-C", "OW-D")
            }
            doc["visits"].append(row)
            print(step, fast, late, file=sys.stderr, flush=True)
        p = call("eval-file", LOG, "poll", "5", day(7))
        doc["future"] = [p.returncode, len(p.stdout)]
        doc["close"] = ask("clerk", op="close")
        return doc


if __name__ == "__main__":
    if not (
        HERE == Path("/lab/optional")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and len(sys.argv) == 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), separators=(",", ":")))
