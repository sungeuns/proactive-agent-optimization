"""One real scheduled agent, lab Woo API, private persistent inbox and isolated desktop."""

import hashlib
import json
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_landed_live as prior
from . import catch_renew_pocket_cases as cases

b, shop, need, now = prior.b, prior.shop, prior.need, prior.now
oc = b.oc
base = oc.HOME / "watch"
SKU = cases.f.KEY
KEY = cases.f.address(0)
APP = Path("/app.pyz")
INBOX = base / "device.db"
SLOT = 9000


def local(*args):
    result = subprocess.run(
        ["/usr/bin/python3", "-I", "-B", "-S", str(APP), *args],
        capture_output=True,
        check=True,
        timeout=5,
    )
    return result.stdout.decode().strip()


def run():
    b.bootstrap()
    base.mkdir(mode=0o700)
    data = {
        "cases": [],
        "rows": [],
        "app": hashlib.sha256(APP.read_bytes()).hexdigest(),
        "version": json.loads(Path("/openclaw/package.json").read_bytes())["version"],
    }
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        shop.setup(temp)
        stack.enter_context(patch.object(b.lab.lab.trial.rt, "HERE", temp))
        ask, ids, port, secret, log = stack.enter_context(b.lab.native.store(False))
        ask("bell", op="reset", until=now() // 1000 + 360, mask=0)
        data.update(versions=ask("versions"), seed=ask("headroom", op="seed"))
        screen = stack.enter_context(b.lab.nd.desktop())
        data["blank"] = screen.snapshot()
        csv = base / "current.csv"

        def update(unit, fee, end, publish=True):
            r = ask("headroom", op="landed", terms=[unit, fee, 5000, False])
            need(r[2:] == [SKU, unit, [fee, 5000], True, end, [0, 0, 0]])
            if publish:
                data["rows"].append([r[1], unit, fee, unit + fee, end])
            return r

        def sheet(ix):
            return cases.feed(KEY, data["rows"], ix)

        with oc.gateway():
            argv = [
                "/usr/bin/python3",
                "-I",
                "-B",
                "-S",
                "/lab/optional/catch_renew_pocket_tick.py",
            ]
            installed = json.loads(
                oc.cli(
                    "automations",
                    "create",
                    "--every",
                    "9s",
                    "--name",
                    "inbox",
                    "--command-argv",
                    json.dumps(argv),
                    "--command-cwd",
                    str(oc.HOME),
                    "--no-deliver",
                    "--json",
                )
            )
            need(
                installed["payload"]["kind"] == "command"
                and installed["delivery"]["mode"] == "none"
            )
            data["schedule"] = installed["schedule"]
            anchor = data["schedule"]["anchorMs"]
            need(data["schedule"]["everyMs"] == SLOT)
            for j, ix in enumerate(
                (
                    [0, 1, 2],
                    [0, 1, 2],
                    [2, 3, 4],
                    [4, 6],
                    [4, 5, 6],
                    [6, 7, 8],
                    [8, 9, 10],
                )
            ):
                due = anchor + (j + 1) * SLOT
                limit = (due + 4700) // 1000 * 1000
                end = limit + (SLOT if j in (0, 3) else 0)
                b.wait(due - 4400)
                changes = []
                if j not in (1, 4):
                    ask("bell", op="deal", mask=0, until=end // 1000)
                    if j == 0:
                        changes.append(update(95000, 4000, end))
                        csv.write_text(sheet([0]))
                        data["start"] = json.loads(
                            local("start", INBOX, csv, "100000", "--consent")
                        )
                    changes.append(update(97000, 3001, end))
                    changes.append(
                        update(
                            [95000, 95000, 94000, 93000, 93000, 92000, 91000][j],
                            4000,
                            end,
                        )
                    )
                payload = sheet(ix)
                if j in (0, 1):
                    csv.write_text(payload)
                    payload = local("publish", csv)
                if j == 5:
                    changes.append(update(97000, 3001, end, False))
                if j == 6:
                    data["stop"] = json.loads(local("revoke", INBOX))
                task = base / "incoming"
                task.write_bytes(
                    b.wire.encode([j, port, secret, ids[SKU], KEY, payload])
                )
                issued = now()
                need(issued < due)
                task.replace(base / "task")
                out = base / f"result{j}"
                while not out.exists() and now() < limit - 1600:
                    b.wait(now() + 20)
                result = json.loads(out.read_bytes())
                receive = json.loads(local("take", INBOX))
                show = (
                    {"agent": [SKU, receive["total"]]}
                    if receive["status"] == "ready"
                    else {}
                )
                stamp = now()
                frames = b.display(
                    {"agent": screen}, {"agent": data["blank"]}, show, limit, j
                )
                repeated = json.loads(local("take", INBOX))
                c = {
                    "j": j,
                    "due": due,
                    "issued": issued,
                    "changes": changes,
                    "result": result,
                    "ix": ix,
                    "payload": payload,
                    "take": receive,
                    "repeat": repeated,
                    "shown": stamp,
                    "frames": frames,
                    "end": limit,
                    "expiry": end,
                }
                data["cases"].append(c)
                (b.OUT / f"{j}.json").write_bytes(b.wire.encode(c))
                print(j, result[1] - due, result[3:5], receive["status"], flush=True)
            (base / "task").unlink()
            job = installed["id"]
            raw = oc.cli("automations", "runs", "--id", job, "--limit", "50")
            need(all(name not in raw for name in ("WX-101", "63122", secret)))
            data["jobs"] = [
                [r["runAtMs"], r["durationMs"], r["status"], r.get("delivered", False)]
                for r in json.loads(raw)["entries"]
                if r["jobId"] == job
            ]
        data["requests"] = len(log.read_text().splitlines())
        data["orders"] = ask("orders")["count"]
        data["references"] = prior.reference(
            screen, data["blank"], [97000, 98000, 99000]
        )
        (b.OUT / "trial.json").write_bytes(b.wire.encode(data))
        print("finished", data["requests"], flush=True)


if __name__ == "__main__":
    run()
