"""One warmed private process and framebuffer per virtual display."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_finishline_device as lab
from . import catch_renew_finishline_device_live as live

nd = live.nd
MODULE = "optional.catch_renew_finishline_device_parallel_live"


def calibrate(s, slot):
    n = 12 if slot >= 4 else 6 if slot % 2 else 1
    length = 12 if n == 1 else 1
    blank = s.stable()
    bank = []
    ids = [live.show(s, [0] * length) for _ in range(n)]
    for k in (0, *range(1, len(live.MENU)), 0):
        if bank:
            for ref in ids:
                lab.need(live.show(s, [k] * length, ref) == ref)
        key = s.stable(blank)
        data = s.pixels()
        lab.need(lab.sha(data) == key)
        rows = live.rows_of(data)
        lab.need(len(rows) == n * length)
        bank.append(rows)
    lab.need(bank[0] == bank[-1])
    for ref in ids:
        s.close(ref)
    lab.need(s.stable(key) == blank)
    return blank, bank


def work(slot):
    lab.need(slot in range(6))
    nd.CONFIG = live.THIN if slot >= 4 else live.CONFIG
    with nd.desktop() as s:
        blank, bank = calibrate(s, slot)
        captures = {}
        runs = []
        print("ready", slot, file=sys.stderr, flush=True)
        for rep in range(lab.REPS):
            for idx, _ in enumerate(lab.EXTENDED):
                for m in lab.METHODS:
                    if lab.lane(idx, rep, m) != slot:
                        continue
                    with (
                        patch.object(lab, "SCENES", lab.EXTENDED),
                        patch.object(lab, "METHODS", (m,)),
                        patch.object(lab, "lane", return_value=slot),
                    ):
                        runs.append(live.run_group(idx, rep, [s] * 6, captures, blank))
        print(
            json.dumps(
                {
                    "slot": slot,
                    "controls": bank,
                    "blank": blank,
                    "images": captures,
                    "groups": runs,
                    "version": list(s.notify.GetServerInformation()),
                },
                separators=(",", ":"),
            )
        )


def launch(slot):
    result = subprocess.run(
        [sys.executable, "-B", "-m", MODULE, "--worker", str(slot)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        timeout=160,
        check=True,
    )
    return json.loads(result.stdout)


def run():
    live.private()
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        work(int(sys.argv[2]))
        return
    lab.need(sys.argv[1:] == ["--parallel"])
    with ThreadPoolExecutor(max_workers=6) as pool:
        workers = list(pool.map(launch, range(6)))
    print(
        json.dumps(
            {
                "workers": workers,
                "parallel": lab.sha(Path(__file__).read_bytes()),
                "source": lab.sha(Path(nd.__file__).read_bytes()),
                "renderer": lab.sha(Path(live.__file__).read_bytes()),
            },
            separators=(",", ":"),
        )
    )


if __name__ == "__main__":
    run()
