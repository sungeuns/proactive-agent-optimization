"""Give two local observers the identical SSE bytes and vary native display time."""

import sys
from unittest.mock import patch

from . import catch_renew_cartbell_capture as origin
from . import catch_renew_cartbell_directed as approach
from .catch_renew_cartbell_capture import ROOT, change, need, old

SETTINGS = [
    ("price", 80, "queenHigh", 520),
    ("slowPrice", 330, "queenHigh", 760),
    ("fee", 300, "feeOn", 1340),
    ("fastFreight", 60, "freightOn", 1180),
    ("held", 0, "silentHold", 840),
    ("slowHold", 360, "silentHold", 840),
    ("reserve", 240, "silentHold", 670),
    ("late", 220, "silentHold", 1840),
    ("early", 100, "silentHold", 395),
    ("brief", 90, "queenHigh", 0),
    ("slowBrief", 260, "queenHigh", 0),
    ("freight", 440, "freightOn", 1200),
]
FILES = [
    "research/catch-renew-cartbell-duration-plan.ko.md",
    "optional/catch_renew_cartbell_duration.py",
]
base = origin.sandbox


def plan(mode):
    rows = []
    for name, lag, op, wait in SETTINGS[::-1] if mode == "repeat" else SETTINGS:
        for cmd, delay, pause in [
            ("idle", 0, False),
            ("queenLow", 0, False),
            (op, wait, op != "silentHold"),
        ]:
            rows.append([name, cmd, delay, lag, pause, False])
        if op != "queenHigh":
            for cmd in ("queenHigh", origin.RESET[op]):
                rows.append([name, cmd, 0, lag, False, False])
    rows.append([name, "idle", 0, lag, False, False])
    return rows


def screen():
    original = (ROOT / origin.EXTRA[2]).read_text()
    return change(original, ", 2100)", ", 2100 if i<=2 else 650)").encode()


def driver():
    return change(
        origin.driver().decode(),
        "assert.equal(fs.writeSync(pipes[i], payload), payload.length);",
        """if(i>=2) {
       const pair=process.argv[2]==="repeat"?[i,i-2]:[i-2,i];
       for(const target of pair) assert.equal(fs.writeSync(pipes[target],payload),payload.length);
       }""",
    ).encode()


def sources():
    return (
        approach.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}
        | {
            "pairedHost": old.lab.digest(driver()),
            "pairedScreen": old.lab.digest(screen()),
        }
    )


def sandbox(folder):
    command = base(folder)
    file = folder / "screen.py"
    file.write_bytes(screen())
    command[command.index(ROOT / origin.EXTRA[2])] = file
    (folder / "host.cjs").write_bytes(driver())
    return command


def path(mode):
    need(mode in ("first", "repeat"))
    return ROOT / f"results/measured/catch-renew-cartbell-duration-{mode}.json"


def measure(mode):
    before = sources()
    with patch.object(approach, "plan", plan), patch.object(origin, "sandbox", sandbox):
        result = approach.measure(mode)
    old.exact(before, sources())
    result["sources"] = before
    return result


if __name__ == "__main__":
    for name in sys.argv[1:]:
        dest = path(name)
        need(not dest.exists())
        raw = old.lab.canonical(measure(name))
        with dest.open("xb") as f:
            f.write(raw)
        print(name, old.lab.digest(raw), flush=True)
