"""Measure a pending packing estimate using a disposable WooCommerce shop and private Dunst."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

from tools import notice, notice_owner, notice_window, settle, settle_kit
from tools.notice import c, h, require

from . import select_live as f

ROOT = settle_kit.ROOT
PLAN = ROOT / "research/settle-plan.ko.md"
A, NONE, ALL = (2200, 0, 0), (0, 0, 0), (2200, 2200, 2200)
CASES = {
    "steady": (NONE, NONE, 0, 0),
    "urgent": (NONE, NONE, 0, 0),
    "raise": (NONE, A, 450, 750),
    "waive": (A, NONE, 450, 750),
    "block": (NONE, ALL, 450, 750),
    "open": (ALL, NONE, 450, 750),
    "slow": (NONE, A, 1000, 1300),
    "short": (NONE, A, 1000, 550),
    "late": (NONE, A, 450, 750),
    "lost": (NONE, A, 450, 0),
    "cancel": (NONE, NONE, 450, 750),
    "long": (NONE, A, 1000, 2200),
}
MODES = ("plain", "pace", "html", "data", "guard")
now, wait = c.millis, f.prior.wait
digest = lambda raw: hashlib.sha256(raw).hexdigest()
SETUP = """
$lab = getenv('OW_LAB');
define('OFFERWATCH_SETTLE',file_get_contents($lab.'/reader'));
require $lab.'/trial/offerwatch-settle/offerwatch-settle.php';
add_filter('offerwatch_settle_snapshot', static function () use ($lab) {
    return json_decode(file_get_contents($lab.'/pending'),true,3,JSON_THROW_ON_ERROR);
});
"""


@contextmanager
def store(code):
    database = f.s.runtime.database
    original = f.s.response
    traces = []
    folders = []

    @contextmanager
    def root(dest, base, exe, env):
        with database(dest, base, exe, env) as password:
            folders.append(dest)
            yield password

    def record(endpoint, method, path, headers, body):
        start = now()
        status, fields, raw = original(endpoint, method, path, headers, body)
        end = now()
        data = json.loads(raw)
        if type(data) is list:
            marker = [
                [
                    item["id"],
                    settle.delay(item, "html" if path == f.s.WITH_HTML else "data"),
                ]
                for item in data
            ]
        else:
            marker = data.get("extensions", {}).get(settle.KEY)
        traces.append([start, end, marker])
        return status, fields, raw

    with (
        patch.object(f.s.runtime, "database", root),
        patch.object(f.s, "response", record),
        f.s.merchant("select") as shop,
    ):
        (base,) = folders
        require(base.parent == Path("/tmp") and base.name.startswith("ow-wc-"))
        with zipfile.ZipFile(io.BytesIO(code)) as z:
            z.extract("offerwatch-settle/offerwatch-settle.php", base / "trial")
        with (base / "trial/offerwatch-select/offerwatch-select.php").open("a") as out:
            out.write(SETUP)

        revision = 0

        def update(pending):
            nonlocal revision
            revision += 1
            file = base / "new"
            file.write_bytes(c.compact({"_rev": revision} | pending))
            file.replace(base / "pending")

        def configure(mode):
            (base / "reader").write_text(mode)
            update({})
            traces.clear()

        yield (*shop[:4], configure, update, traces)


def trial(
    folder,
    home,
    case,
    mode,
    link,
    audit,
    screen,
    assign,
    cart,
    policy,
    configure,
    update,
    traces,
    *,
    scenario=None,
    width=None,
    gate_factory=None,
):
    before, after, offset, estimate = scenario if scenario is not None else CASES[case]
    row = {"case": case, "mode": mode, "gates": []}

    def sums():
        return [cart(f"cart:{i}")["total"] for i in (10, 11, 12)]

    require(assign(list(before)) == list(before))
    row["before"] = sums()
    audit.rows.clear()
    series = []
    done = Event()

    def send(alert, duration):
        require(alert["total"] == 100000)
        row["sent"] = now()
        return screen.send("bouquet_" + alert["sku"][-1], timeout=duration)

    def close(handle):
        screen.close(handle)
        row["closed"] = now()

    display = f.prior.b.Display(send, close)
    gate = (
        gate_factory(policy["watch"], display)
        if gate_factory
        else (
            notice_window.Window(policy["watch"], display, "pace")
            if mode == "pace"
            else notice.Gate(policy["watch"], display, "plain")
        )
    )
    configure(mode)

    def observe():
        wall, mono = now(), f.prior.lab.x.ms()
        while not done.is_set():
            f.prior.lab.observe([screen], [series], row["start"])
            gate.poll()
            done.wait(0.009)
        f.prior.lab.check_drift(wall, mono)

    def mark():
        items = [
            10 + i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b
        ] or [10]
        update({i: row["launch"] + estimate for i in items})
        row["marked"] = now()

    def merchant():
        if not offset:
            return
        if case == "late":
            wait(row["launch"] + 300)
            mark()
        wait(row["launch"] + offset)
        row["save"] = [now()]
        value = assign(list(after))
        row["save"].append(now())
        require(value == list(after))
        update({})
        row["clear"] = now()

    def window():
        row["origin"] = now()
        opened = row["origin"] + 100
        row["until"] = opened + (
            width if width is not None else 600 if case == "urgent" else 1600
        )
        return opened, row["until"]

    jobs = []
    with ThreadPoolExecutor(4) as pool:
        row["start"] = now()
        thread = Thread(target=observe, daemon=True)
        thread.start()
        try:
            time.sleep(0.075)
            row["launch"] = now()
            if estimate and case != "late":
                mark()
            jobs.append(pool.submit(merchant))
            with subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    f.BOOT,
                    link[0],
                    folder / "watch.zip",
                    "tick",
                    home,
                    "--reader",
                    "plain" if mode == "pace" else mode,
                ],
                env={
                    "HOME": str(folder),
                    "SSL_CERT_FILE": link[1],
                    "PATH": os.defpath,
                    "LANG": "C.UTF-8",
                },
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as proc:
                try:
                    result = notice_owner.collect(
                        proc, gate, window, trace=row["gates"]
                    )
                except ValueError:
                    require(
                        proc.returncode == 2
                        and proc.stderr.read().startswith(b"No confirmed alert.")
                    )
                    result = {
                        "state": "rejected",
                        "alerts": [],
                        "hide": [],
                        "next": None,
                    }
            row["result"] = result
            row["answered"] = now()
            require(len(jobs) == 1)
            wait(row["answered"] + 150)
            row["attempt"] = now()
            row["delivered"] = gate.deliver(result)
            jobs[0].result(timeout=8)
            if row["delivered"]:
                stop = row["sent"] + 3310
                while now() < stop and "closed" not in row:
                    time.sleep(0.01)
            time.sleep(0.12)
            row["dismissed"] = now()
            gate.stop()
            time.sleep(0.22)
            require(thread.is_alive())
        finally:
            done.set()
            thread.join(2)
            gate.stop()
    row["frames"] = f.prior.lab.encode(series)
    row["server"] = traces.copy()
    row["traffic"] = audit.rows.copy()
    row["restart"] = f.invoke("tick", home, folder / "watch.zip", link)
    require(row["restart"]["state"] == "done")
    require(f.invoke("stop", home, folder / "watch.zip", link)["state"] == "stopped")
    require(not audit.failed and audit.rows == row["traffic"])
    row["actual"] = sums()
    return row


def run():
    code = settle_kit.package()
    require(code == settle_kit.ZIP.read_bytes())
    report = {
        "launcher": digest(code),
        "plan": digest(PLAN.read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
        "batches": [],
    }
    print(report, flush=True)
    progress = ROOT / "artifacts/settle-release-progress.json"
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        store(code) as (cart, change, assign, endpoint, configure, update, traces),
        f.s.relay(endpoint) as (link, audit),
        f.desktop() as screen,
    ):
        root = Path(tmp)
        (root / "watch.zip").write_bytes(code)
        report["calibration"] = {v: k for k, v in screen.templates.items()}
        for offset in (0, 4, 8):
            change([[i, None, None, None] for i in (10, 11, 12)])
            epoch = int(time.time())
            policy = f.s.field.lab.grant(epoch * 1000, "plain")
            policy.update(times=[epoch + 10], until=epoch + 244, lead=7)
            queue = []
            for i in range(offset, offset + 4):
                key = list(CASES)[i]
                m = i % 5
                for mode in MODES[m:] + MODES[:m]:
                    home = root / (key + "-" + mode)
                    h.begin(home, policy, "address")
                    queue.append((home, key, mode))
            wait((epoch + 7) * 1000)
            sale = int(time.time())
            require(sale <= epoch + 9)
            edits = change([[i, sale, epoch + 241, 97500] for i in (10, 11, 12)])
            batch = {"epoch": epoch, "edits": edits, "rows": []}
            report["batches"].append(batch)
            wait((epoch + 10) * 1000)
            for home, case, mode in queue:
                row = trial(
                    root,
                    home,
                    case,
                    mode,
                    link,
                    audit,
                    screen,
                    assign,
                    cart,
                    policy,
                    configure,
                    update,
                    traces,
                )
                batch["rows"].append(row)
                print(
                    case,
                    mode,
                    row["result"]["state"],
                    row["server"][0][-1],
                    row["server"][-1][-1],
                    row["frames"]["states"],
                    flush=True,
                )
                progress.write_bytes(c.compact(report))
            require(now() < (epoch + 233) * 1000)
    return report


if __name__ == "__main__":
    raw = c.compact(run())
    require(all(x not in raw for x in (b"Cart-Token", b"X-OfferWatch-", b'"04524"')))
    (ROOT / "results/settle-release.json").write_bytes(raw + b"\n")
