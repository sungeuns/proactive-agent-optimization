"""Fresh trial. Two private sandboxes share only serialized public price observations."""

import base64
import json
import select
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from tools.offerwatch_renew_cartbell import Publisher

from . import catch_renew_cartbell_store as store
from . import catch_renew_quietbell_capture as previous
from .catch_renew_quietbell_capture import ROOT, change, old

need = old.need
now = store.now
LAB = "optional/catch_renew_cartbell_"
EXTRA = [LAB + k for k in ("capture.py", "live.cjs", "screen.py")] + [
    "tools/offerwatch_renew_cartbell.py",
    "research/catch-renew-cartbell-plan.ko.md",
]

# ID, extra one-way transport lag in ms, last operation, pre-announcement, lost hook.
CASES = [
    ("price", 0, "queenHigh", True, None),
    ("freight", 180, "freightOn", True, None),
    ("fee", 0, "feeOn", True, None),
    ("held", 0, "silentHold", False, None),
    ("lostStart", 180, "queenHigh", True, "queenLow"),
    ("lostEnd", 0, "queenHigh", False, "queenHigh"),
    ("rename", 0, "queenHigh", True, None),
    ("brief", 0, "queenHigh", True, None),
    ("slowPrice", 180, "queenHigh", True, None),
    ("slowHold", 180, "silentHold", False, None),
    ("slowFee", 180, "feeOn", True, None),
    ("slowBrief", 180, "queenHigh", True, None),
    ("fastFreight", 0, "freightOn", True, None),
]
RESET = {"freightOn": "freightOff", "feeOn": "feeOff", "silentHold": "silentRelease"}
MODE = ("first", "repeat", "probe")


def plan(mode):
    need(mode in MODE)
    cases = CASES if mode == "first" else CASES[::-1]
    if mode == "probe":
        cases = [CASES[i] for i in (0, 3, 6, 9)]
    rows = []

    def add(op, delay=0, withdraw=False, lost=False):
        rows.append([name, op, delay, lag, withdraw, lost])

    for name, lag, end, pause, lost in cases:
        add("idle")
        add("queenLow", lost=lost == "queenLow")
        if name == "rename":
            add("rename", withdraw=True)
        add(end, 0 if name.lower().endswith("brief") else 820, pause, lost == end)
        if end != "queenHigh":
            add("queenHigh")
            add(RESET[end])
            if end == "silentHold":
                add("queenHigh")
        if name == "lostEnd":
            add("feeOn", 550)
            add("feeOff")
    add("idle")
    return rows


def driver():
    s = previous.driver().decode()
    s = (
        s[: s.index("const codes =")]
        + """
const codes=["OW-Q"];
const market={shop:"shop",zone:"04524",block:"queen-one",codes,until:Date.now()+180000};
const caps=[100000,100000,100000,100000];
"""
        + s[s.index("const read =") :]
    )
    s = change(s, 'sku: id === 4 ? "OW-B" : "OW-A",', 'sku: "OW-Q",')
    begin = s.index("const bell =")
    end = s.index("async function trial()")
    s = s[:begin] + (ROOT / EXTRA[1]).read_text() + "\n" + s[end:]
    return (
        s[: s.index("    trace.runs=")]
        + """
    trace.stream=await measure(devices);
    """
        + s[s.index("await view.close();") :]
    ).encode()


def visual():
    return change(
        previous.programs()["visual.cjs"].decode(),
        "optional.catch_renew_quietbell_screen",
        "optional.catch_renew_cartbell_screen",
    ).encode()


def sandbox(folder):
    cmd = previous.sandbox(folder)
    (folder / "host.cjs").write_bytes(driver())
    (folder / "visual.cjs").write_bytes(visual())
    idx = cmd.index("--remount-ro")
    cmd[idx:idx] = ["--ro-bind", ROOT / EXTRA[2], "/lab/" + EXTRA[2]]
    return cmd


def sources():
    return (
        previous.sources()
        | store.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in EXTRA}
        | {
            "cart-driver": old.lab.digest(driver()),
            "cart-visual": old.lab.digest(visual()),
        }
    )


@contextmanager
def launch(cmd, env):
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT, env=env
    ) as child:
        try:
            yield child
            need(child.wait(timeout=12) == 0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def read(child):
    need(select.select([child.stdout], [], [], 45)[0])
    raw = child.stdout.readline(32000000)
    need(raw.endswith(b"\n"))
    return json.loads(raw, object_pairs_hook=old.lab.unique)


def wait(target):
    time.sleep(max(0, (target - now()) / 1e6))


def send(agent, i, payload, at, meta):
    frame = (json.dumps([i, base64.b64encode(payload).decode("ascii")]) + "\n").encode()
    wait(at)
    meta["sent"] = now()
    agent.stdin.write(frame)
    agent.stdin.flush()


def sequence(agent, shop, market, mode):
    writers = [Publisher(**market) for _ in range(4)]
    rows = []
    with ThreadPoolExecutor(max_workers=1) as tx:
        jobs = []

        def publish(i, action, data):
            writer = writers[i]
            stamp = time.time_ns() // 1000000
            seq = writer.last.revision + 1 if writer.last else 1
            packet = writer.issue(seq, stamp, action, data)
            meta = {
                "i": i,
                "seq": seq,
                "stamp": stamp,
                "ready": now(),
                "bytes": len(packet),
                "action": action,
                "data": data,
            }
            row["packets"].append(meta)
            jobs.append(
                tx.submit(send, agent, i, packet, meta["ready"] + lag * 1000, meta)
            )

        for item in plan(mode):
            _name, op, delay, lag, pause, lost = item
            if rows:
                wait(rows[-1]["store"]["after"] + delay * 1000)
            row = {"step": item, "packets": []}
            if pause:
                publish(3, "withdraw", [])
            row["ask"] = now()
            shop.stdin.write((op + "\n").encode())
            shop.stdin.flush()
            result = row["store"] = read(shop)
            row["received"] = now()
            need(result["op"] == op)
            for i in range(3, -1, -1) if mode == "repeat" else range(4):
                if i or not rows or (result["native"] and not lost):
                    publish(i, "check", [result["full" if i < 2 else "select"]])
            row["basket"] = read(shop)
            rows.append(row)
            for job in jobs:
                job.result()
            jobs.clear()
    return rows


def path(mode):
    need(mode in MODE)
    return ROOT / f"results/measured/catch-renew-cartbell-{mode}.json"


def measure(mode):
    need(mode in MODE)
    reverse = mode == "repeat"
    before = sources()
    with (
        tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as folder,
        launch(store.command(reverse), {"PATH": "/usr/bin:/bin"}) as shop,
        launch([*sandbox(Path(folder)), mode], {}) as agent,
    ):
        setup = read(shop)
        market = read(agent)["ready"]
        need(setup["ready"])
        rows = sequence(agent, shop, market, mode)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = read(shop)
        time.sleep(0.32)
        agent.stdin.close()
        trial = read(agent)
    old.exact(before, sources())
    return {
        "sources": before,
        "mode": mode,
        "market": market,
        "setup": setup,
        "rows": rows,
        "close": close,
        "trial": trial,
    }


def main():
    for mode in sys.argv[1:]:
        dst = path(mode)
        need(not dst.exists())
        data = measure(mode)
        trial = data["trial"]["stream"]
        print(
            mode,
            len(data["rows"]),
            len(trial["capture"]["frames"]),
            trial["stats"],
            flush=True,
        )
        if mode != "probe":
            raw = old.lab.canonical(data)
            with dst.open("xb") as f:
                f.write(raw)
            print(old.lab.digest(raw), flush=True)


if __name__ == "__main__":
    main()
