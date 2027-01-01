"""Replay the bundled first-watch fixtures through the local MCP server. No delivery."""

import json
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE / "OfferWatch-Stitch.pyz"


def milliseconds():
    return time.time_ns() // 1_000_000


def replay(home):
    if not APP.is_file():
        raise SystemExit("Extract OfferWatch-Stitch.zip and run try.py beside the pyz")
    sys.path.insert(0, str(APP))
    from tools import offerwatch_renew_reprice as host

    def run(*args):
        return subprocess.check_output(host.cli(APP, *args), timeout=10)

    def status(*args):
        return json.loads(run(*args))["status"]

    db, sale = home / "watch.db", home / "notice"
    archive, watch, bill = (
        home / "independent.json",
        home / "watch.csv",
        home / "cart.csv",
    )
    host.update(watch, (HERE / "watch.csv").read_bytes())
    host.update(archive, b"pending")
    for flag in ("--consent", "--include-current"):
        denied = subprocess.run(
            host.cli(APP, "enroll", db, watch, flag),
            capture_output=True,
            check=False,
            timeout=10,
        )
        host.require(denied.returncode == 2 and not db.exists())
    steps = [status("enroll", db, watch, "--consent", "--include-current")]

    # Keep all demo timestamps on the same UTC day, even just before midnight.
    remaining = 86400000 - milliseconds() % 86400000
    if remaining < 12000:
        time.sleep(remaining / 1000 + 0.1)
    seen = milliseconds()
    through = datetime.fromtimestamp(seen // 1000, UTC).date() - timedelta(days=1)
    inputs = [home / (k + ".json") for k in "ABC"]

    def price_file(k):
        return run(
            "archive", HERE / (k + ".csv"), "--through", through.isoformat(), "--full"
        )

    for k, file in zip("ABC", inputs, strict=True):
        host.update(file, price_file(k))

    def guarded():
        return subprocess.check_output(
            [sys.executable, "-I", "-B", "-S", HERE / "agreement.py", sale, *inputs],
            timeout=10,
        )

    def publish(fmt):
        host.update(
            sale,
            run(
                "publish",
                HERE / "seller.csv",
                "--format",
                fmt,
                "--revision",
                9,
                "--observed-ms",
                seen,
                "--until-ms",
                seen + 25000,
                "--available",
                1,
            ),
        )

    publish("html")
    with host.listen(APP, db, sale) as session:
        host.require(session.items() == [])
        steps.append(status("inspect", db, sale))
        host.update(archive, run("combine", sale, *inputs, "--method", "single"))
        host.require(status("inspect", db, sale) == "hold")
        steps.append("hold")
        record = guarded()
        host.require(record == run("combine", sale, *inputs))
        host.update(archive, record)
        host.require(session.wake(4))
        items = session.items()
        host.require(
            items
            == [
                {
                    "sku": "RP-01",
                    "revision": 9,
                    "total": 100000,
                    "until": seen + min(25000, 86400000 - seen % 86400000),
                }
            ]
        )
        steps.append(status("inspect", db, sale))

    publish("json")
    with host.listen(APP, db, sale) as session:
        restored = session.items()
        host.require(restored == items)
        # Revoke the price evidence, then restore it. No claim while pending.
        host.update(archive, b"pending")
        host.require(session.items() == [])
        host.update(archive, guarded())
        host.require(session.items() == items)
        # Only the fixture uses a placeholder timestamp. Never redate live evidence.
        template = (HERE / "cart.csv").read_bytes()
        host.require(template.count(b",1800000001000,") == 1)
        host.update(
            bill, template.replace(b",1800000001000,", f",{milliseconds()},".encode())
        )
        steps.append(status("claim", db, sale, bill))
        host.require(session.items() == [])

    with host.listen(APP, db, sale) as session:
        host.require(session.items() == [])
        steps.append(status("claim", db, sale, bill))
        steps.append(status("revoke", db))
        host.require(status("inspect", db, sale) == "revoked" and session.items() == [])
    host.require(
        steps
        == ["watching", "pending", "hold", "check", "claimed", "consumed", "revoked"]
    )
    return {"steps": steps, "afterRestart": len(restored), "sent": 0, "orders": 0}


if __name__ == "__main__":
    if not sys.flags.isolated:
        sys.exit(subprocess.call([sys.executable, "-I", "-B", "-S", __file__]))
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(replay(Path(tmp).resolve())))
