"""Runs only inside the temporary, offline lab launched by catch_renew_bank_host."""

import base64
import json
import os
import socket
import subprocess
import sys
import time
import zlib
from pathlib import Path

import native_display as nd

TMP = Path("/tmp")
KINDS = ("expire", "bank", "now", "dense", "mismatch", "off", "idle")
AMOUNTS = [
    100000,
    *([99000] * 6),
    102000,
    100000,
    102000,
    99000,
    102000,
    98000,
    98000,
    98000,
]


def tick():
    return time.time_ns() // 1000000


def save(name, value):
    tmp = TMP / (name + ".new")
    tmp.write_text(json.dumps(value, separators=(",", ":")))
    tmp.replace(TMP / (name + ".json"))


def update(day, start, kind, html):
    at = tick()
    until = at + 1800
    amount = AMOUNTS[day]
    table = [
        ["Encore1", "Lab", "04524", day + 1],
        ["P", "Mug", at, amount - 4000, 4000, 1, until, start or at],
    ]
    if day and kind not in ("now", "dense") and AMOUNTS[day - 1] > amount:
        table.append(["W", 1, day, AMOUNTS[day - 1]])
    raw = json.dumps(table, separators=(",", ":"))
    mime = "application/json"
    if html:
        raw = (
            "<table>"
            + "".join(
                "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
                for row in table
            )
            + "</table>"
        )
        mime = "text/html"
    # Independent synthetic quote. No public price is copied into its total.
    totals = {8: 100001 if kind == "mismatch" else 100000, 10: 99000, 12: 98000}
    q = {
        "shop": "Lab",
        "zone": "04524",
        "sku": "Mug",
        "round": day + 1,
        "currency": "KRW",
        "quantity": 1,
        "until": until,
        "total": totals.get(day, 0),
        "available": day in (8, 10),
    }
    save("clock", {"day": day})
    save("checkout", q)
    save("snapshot", {"day": day, "data": raw, "mime": mime})
    return {"at": at, "raw": raw, "day": day, "quote": q}


def trial(screen, kind, html):
    for name in ("seller", "cashier", "host"):
        (TMP / (name + ".jsonl")).write_text("")
    save(
        "watch",
        {
            "active": kind != "off",
            "monitor": kind != "idle",
            "max": 1 if kind == "expire" else 2,
            "limit": 100000,
        },
    )
    snapshots = [update(0, None, kind, html)]
    data = {"kind": kind, "html": html, "snapshots": snapshots}
    env = dict(
        os.environ, DBUS_SESSION_BUS_ADDRESS=screen.env["DBUS_SESSION_BUS_ADDRESS"]
    )
    with subprocess.Popen(
        ["/lab/node", "/lab/worker.cjs", "host"],
        text=True,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as process:
        try:
            line = process.stdout.readline()
            if not line:
                raise RuntimeError("host failed during setup")
            data["runtime"] = json.loads(line)
            for day in [1, 7, 8, 9, 10, 11, 12, 14]:
                if day == 9 and kind != "dense":
                    continue
                record = update(day, snapshots[0]["at"], kind, html)
                samples = []
                start = record["at"]
                duration = 2060 if day in (8, 10, 12) else 160
                for target in range(0, duration + 1, 20):
                    delay = start + target - tick()
                    if delay > 0:
                        time.sleep(delay / 1000)
                    samples.append([tick() - start, screen.state()])
                record["frames"] = samples
                snapshots.append(record)
                nd.must(process.poll() is None, "OpenClaw host quit")
            process.stdin.write("end\n")
            process.stdin.flush()
            nd.must(process.wait(timeout=10) == 0, "OpenClaw failed")
        finally:
            if process.poll() is None:
                process.kill()
    for name in ("seller", "cashier", "host"):
        data[name] = [
            json.loads(line)
            for line in (TMP / (name + ".jsonl")).read_text().splitlines()
        ]
    print(
        kind,
        html,
        [x["status"] for x in data["host"]],
        [
            (x["day"], x["frames"][-1], sum(s != "blank" for _, s in x["frames"]))
            for x in snapshots[1:]
            if x["day"] in (8, 10, 12)
        ],
        file=sys.stderr,
        flush=True,
    )
    return data


def main():
    nd.must(
        Path.cwd() == Path("/tmp/workspace")
        and not Path("/home").exists()
        and socket.if_nameindex() == [(1, "lo")]
        and not (
            {"DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY"}
            & os.environ.keys()
        ),
        "private namespace missing",
    )
    nd.must(sys.argv[1:] in (["smoke"], ["all"]), "mode")
    os.umask(0o077)
    with nd.desktop() as screen:
        blank = screen.stable()
        screen.templates = {blank: "blank"}

        def picture():
            return base64.b64encode(zlib.compress(screen.pixels())).decode()

        images = {"blank": picture()}
        for n in (100000, 100001, 99000, 99001, 98000, 98001, 100000):
            key = str(n)
            nd.PANEL[key] = ("OfferWatch   /   Mug", f"배송비 포함 {n:,}원")
            handle = screen.send(key)
            val = screen.stable(blank)
            nd.must(screen.templates.get(val, key) == key, "calibration")
            screen.templates[val] = key
            if key in images:
                nd.must(images[key] == picture(), "unstable reference")
            images[key] = picture()
            screen.close(handle)
            nd.must(screen.stable(val) == blank, "did not clear")
        cases = [
            (k, h)
            for i, k in enumerate(KINDS)
            for h in ([True, False] if i % 2 == 0 else [False, True])
        ]
        if sys.argv[1] == "smoke":
            cases = [("bank", True)]
        runs = [trial(screen, kind, html) for kind, html in cases]
        print(
            json.dumps(
                {"keys": screen.templates, "images": images, "runs": runs},
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
