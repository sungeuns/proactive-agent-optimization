"""Time complete fresh-host sessions and paired commands with synthetic local clocks."""

import tempfile
import time

from . import (
    lantern_flash_fast as fast,
)
from . import (
    lantern_flash_host as separate,
)
from . import (
    lantern_flash_warm as shared,
)
from .lantern_flash_trial import ROOT, base, canonical, exact, load, run, seller

ORDER = ("separate", "shared", "shared", "separate") * 2


def sources():
    return (
        run.sources()
        | fast.sources()
        | {
            path: base.digest((ROOT / path).read_bytes())
            for path in (
                "optional/lantern_flash_start_run.py",
                "research/lantern-flash-start-plan.ko.md",
            )
        }
    )


def play(host, record):
    before = time.monotonic_ns()
    log = []
    with host.host() as h:
        info = h.versions()
        exact(info, separate.versions())
        ready = time.monotonic_ns()

        def call(op, body):
            start = time.monotonic_ns()
            reply = h.call(op, body)
            log.append([op, start, reply, time.monotonic_ns()])

        head = seller.head(record["rows"][0]["full"][1][0])
        call("init", head | {"watches": run.roster()})
        call("pending", head)
        for r in record["rows"]:
            notice = r["notice"][1]
            if not notice:
                continue
            # Rebase only the isolated replay, preserving the measured remaining lifetime.
            if notice["seq"] == 2:
                time.sleep(0.003)
            stamp = run.now()
            lifetime = notice["expires"] - r["notice"][2]
            msg = notice | {"at": stamp, "checked": stamp, "expires": stamp + lifetime}
            call("accept", msg)
            call("pending", seller.head(r["full"][1][0]))
            need_time = run.now()
            if need_time >= msg["expires"]:
                raise RuntimeError("Late response")
            if log[-1][2]["ready"]:
                slots = [item["slot"] for item in log[-1][2]["ready"]]
                call("ack", {"seq": msg["seq"], "slots": slots})
    return {
        "variant": host.__name__,
        "version": info,
        "start": before,
        "opened": ready,
        "stop": time.monotonic_ns(),
        "log": log,
    }


if __name__ == "__main__":
    record = load(True)
    data = {"sources": sources(), "rounds": []}
    for name in ORDER:
        obs = play(separate if name == "separate" else shared, record)
        data["rounds"].append(obs)
        print(name, round((obs["stop"] - obs["start"]) / 1e6), flush=True)
    exact(data["sources"], sources())
    with tempfile.NamedTemporaryFile(
        prefix="ow-start-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
