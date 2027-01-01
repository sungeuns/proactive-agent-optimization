"""Replay the three bundled fixtures through the local MCP server. No delivery."""

import hashlib
import json
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE / "OfferWatch-Intraday.pyz"


def milliseconds():
    return time.time_ns() // 1_000_000


def replay(home):
    if not APP.is_file():
        raise SystemExit(
            "Extract OfferWatch-Intraday.zip and run try.py beside the pyz"
        )
    sys.path.insert(0, str(APP))
    from tools import offerwatch_renew_intraday_agent as api
    from tools import offerwatch_renew_reprice as host

    def run(*args):
        return subprocess.check_output(host.cli(APP, *args), timeout=10)

    def status(*args):
        return json.loads(run(*args))["status"]

    db, sale = home / "watch.db", home / "1.json"
    archive, watch, bill = (
        home / api.FILE,
        home / "watch.csv",
        home / "cart.csv",
    )
    host.update(watch, (HERE / "watch.csv").read_bytes())
    host.update(archive, b"pending")
    host.require(
        watch.read_bytes().replace(b"\r\n", b"\n")
        == b"shop,sku,zone,cap_krw,min_drop_krw\nDemo,RP-01,63122,100000,5000\n"
    )
    remaining = 86400000 - milliseconds() % 86400000
    if remaining < 35000:
        time.sleep(remaining / 1000 + 0.1)
    args = ["enroll", db, watch, "--minimum-ms", 1200]
    denied = subprocess.run(
        host.cli(APP, *args), capture_output=True, check=False, timeout=10
    )
    host.require(denied.returncode == 2 and not db.exists())
    steps = [status(*args, "--consent")]
    begin = milliseconds()
    time.sleep(1.25)
    seen = milliseconds()
    today = datetime.fromtimestamp(seen // 1000, UTC).date()

    # Shift only this bundled synthetic week, never real price observations.
    raw = (HERE / "week.csv").read_bytes().replace(b"\r\n", b"\n")
    host.require(
        hashlib.sha256(raw).hexdigest()
        == "2b7ffa566582cc7d8d2257bd650e5331b5ad38f6b9eae7b999e28e4783ea4bf8"
    )
    header, *lines = raw.decode().splitlines()
    past, gap, current = [header], [header], [header]
    for line in lines:
        stamp, tail = line.split(",", 1)
        lag = date(2026, 12, 30) - date.fromisoformat(stamp)
        shifted = (today - lag).isoformat() + "," + tail
        if lag.days == 0:
            current.append(shifted)
        else:
            past.append(shifted)
            if lag.days != 1 or tail.split(",")[1] != "RP-01":
                gap.append(shifted)

    def history(rows):
        prior = home / "prior.csv"
        host.update(prior, ("\n".join(rows) + "\n").encode())
        return run("prior", prior, "--sku", "RP-01", "--today", today.isoformat())

    partial, record = history(gap), history(past)
    daily = home / "daily.csv"
    host.update(daily, ("\n".join(current) + "\n").encode())

    def publish(fmt, flash=False):
        intervals = home / "intervals.csv"
        origin = seen - seen % 86400000
        left = (seen - 100 if flash else begin) - origin
        host.update(
            intervals,
            (api.spans.HEADER + f"\n{left},{seen - origin},105000,1\n").encode(),
        )
        body = run(
            "publish",
            daily,
            "--sku",
            "RP-01",
            "--format",
            fmt,
            "--revision",
            9,
            "--observed-ms",
            seen,
            "--until-ms",
            seen + 25000,
            "--minimum-ms",
            1200,
            "--intervals",
            intervals,
        )
        host.update(sale, body)
        offer, proof, hold = api.decode(body)
        host.require(
            offer == ["Demo", "RP-01", "63122", 9, seen, seen + 25000, 1, 100000]
            and hold == 1200
            and bool(proof) != flash
        )

    publish("html", True)
    with host.listen(APP, db, sale) as session:
        host.require(session.items() == [])
        steps.append(status("inspect", db, sale))
        # Six high prices cannot establish that the price crossed the cap today.
        host.update(archive, partial)
        host.require(session.items() == [])
        steps.append(status("inspect", db, sale))
        host.update(archive, record)
        host.require(session.items() == [])
        steps.append(status("inspect", db, sale))
        with subprocess.Popen(
            host.cli(HERE / "wait.py", db, sale, "--seconds", 5),
            stdout=subprocess.PIPE,
        ) as watcher:
            time.sleep(0.15)
            publish("html")
            found = json.loads(watcher.communicate(timeout=8)[0])
            host.require(watcher.returncode == 0 and found["status"] == "check")
        host.require(session.wake(4))
        items = session.items()
        host.require(found["items"] == items)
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
    # Send a public packet without disclosing cap or device registration.
    source = home / "periods.csv"
    public = home / "public.json"
    host.update(
        source,
        (
            "shop,sku,zone,revision,from_ms,until_ms,unit_krw,shipping_krw,available\n"
            f"Demo,RP-01,63122,8,{begin},{seen},101000,4000,1\n"
            f"Demo,RP-01,63122,9,{seen},{seen + 25000},96000,4000,1\n"
        ).encode(),
    )

    def tool(name, *args):
        return subprocess.check_output(host.cli(HERE / name, *args), timeout=5)

    params = ["--minimum-ms", 1200, "--day", today.isoformat()]
    host.require(
        tool("feed.py", source, *params, "--format", "json") == sale.read_bytes()
    )
    host.update(public, tool("packet.py", "publish", source, *params))
    private = tool("packet.py", "local", public, db)
    host.require(api.decode(private)[0] == api.decode(sale.read_bytes())[0])
    host.update(sale, private)
    with host.listen(APP, db, sale) as session:
        restored = session.items()
        host.require(restored == items)
        # Only the fixture uses a placeholder timestamp. Never redate live evidence.
        template = (HERE / "cart.csv").read_bytes().replace(b"\r\n", b"\n")
        host.require(
            template == b"shop,sku,zone,revision,checked_ms,total_krw,available\n"
            b"Demo,RP-01,63122,9,1800000001000,100000,1\n"
        )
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
        == [
            "watching",
            "pending",
            "hold",
            "unproven",
            "check",
            "claimed",
            "consumed",
            "revoked",
        ]
    )
    return {
        "steps": steps,
        "watchChecks": found["checks"],
        "publicBytes": len(public.read_bytes()),
        "afterRestart": len(restored),
        "sent": 0,
        "orders": 0,
    }


if __name__ == "__main__":
    if not sys.flags.isolated:
        sys.exit(subprocess.call([sys.executable, "-I", "-B", "-S", __file__]))
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(replay(Path(tmp).resolve())))
