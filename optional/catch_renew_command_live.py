"""Offline scheduled client and WooCommerce store in a temporary namespace."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_saves_live as saves

now, need = saves.now, saves.need
lab = saves.lab
HOME = Path("/tmp/home")
STATE = HOME / "state"
CONF = HOME / "config.json"
RUNNER = "/lab/tools/offerwatch_renew_command.cjs"
BASE = ["/runtime/node", "/openclaw/openclaw.mjs"]
PORT = 37431
ST = {
    **os.environ,
    "HOME": str(HOME),
    "OPENCLAW_STATE_DIR": str(STATE),
    "OPENCLAW_CONFIG_PATH": str(CONF),
    "OPENCLAW_DISABLE_BONJOUR": "1",
    "OPENCLAW_NO_RESPAWN": "1",
    "NO_COLOR": "1",
}


def cli(*args):
    p = subprocess.run(
        BASE + list(args), env=ST, capture_output=True, check=False, timeout=40
    )
    if p.returncode:
        raise RuntimeError(p.stderr.decode()[-900:])
    return p.stdout.decode()


@contextmanager
def gateway(on_start=None):
    with (HOME / "gw.log").open("ab") as log:
        proc = subprocess.Popen(
            BASE + ["gateway", "run", "--bind", "loopback", "--port", str(PORT)],
            env=ST,
            stdout=log,
            stderr=log,
        )
        try:
            if on_start:
                on_start()
            for _ in range(500):
                need(proc.poll() is None)
                try:
                    with socket.create_connection(("127.0.0.1", PORT), 0.5):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("gateway slow")
            yield proc
        except Exception:
            print((HOME / "gw.log").read_text()[-1000:])
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    need(sys.argv[1:] in ([], ["--launch"]))
    need(Path.cwd() == Path("/lab") and [x for _, x in socket.if_nameindex()] == ["lo"])
    os.umask(0o077)
    HOME.mkdir()
    CONF.write_text(
        json.dumps(
            {
                "gateway": {
                    "mode": "local",
                    "port": PORT,
                    "auth": {"mode": "token", "token": secrets.token_hex(24)},
                    "controlUi": {"enabled": False},
                },
                "plugins": {"enabled": False},
                "agents": {
                    "defaults": {
                        "workspace": str(HOME / "working"),
                        "heartbeat": {"every": "0m"},
                    }
                },
            }
        )
    )
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        saves.prepare(temp)
        with (
            patch.object(lab.lab.trial.rt, "HERE", temp),
            lab.native.store() as fixture,
            lab.nd.desktop() as screen,
        ):
            result = measure(fixture, screen)
            with Path("/out/trial.json").open("xb") as out:
                out.write(lab.encode(result))
            print("done", result["orders"], len(result["events"]), flush=True)


PRIVATE = HOME / "local"


def atomic(name, raw):
    f = PRIVATE / "stage"
    f.write_bytes(raw)
    f.replace(PRIVATE / name)


def expect(t):
    deadline = now() + 35000
    f = PRIVATE / "review.json"
    while now() < deadline:
        if f.is_file():
            record = json.loads(f.read_bytes())
            if record["at"] > t:
                return record
        time.sleep(0.025)
    raise RuntimeError("missed tick")


def measure(fixture, screen):
    from hashlib import sha256

    import dbus

    ask, ids, port, key, log = fixture
    v = lab.native.Verifier(ids, port, key)
    blank = screen.snapshot()
    PRIVATE.mkdir()
    events = []
    data = {
        "versions": ask("versions"),
        "events": events,
        "orders": [ask("orders")["count"]],
        "screens": [],
        "issues": [],
    }
    since = now()
    data["since"] = since
    seen = {}

    def consent():
        return (PRIVATE / "enabled").read_bytes() == b"on\n"

    def watch():
        lines = ["sku,since_ms,cap_krw,last_alert_ms"] + [
            f"WX-{i},{since},100000,{seen.get(f'WX-{i}', 0)}" for i in range(101, 109)
        ]
        atomic("watch.csv", ("\n".join(lines) + "\n").encode())

    watch()
    atomic("enabled", b"on\n")
    ask("wake", op="reset", round=1)

    def issue(i):
        before = ask("proof")
        normal = ask("wake", op="normal", round=i)
        ask("wake", op="again", round=i)
        current = ask("wake", op="inspect", round=i)
        proof = ask("proof")
        rev = now()
        pending = (
            []
            if i == 1
            else [x[0] for x in proof if x[0] not in ("WX-101", "WX-102", "WX-106")]
        )
        length = 9600 if launch and i == 0 else 35000
        _, page, delta = saves.pages(current, before, proof, rev, rev + length, pending)
        if not pending:
            delta = None
        source = sha256(lab.encode([page, delta])).hexdigest()
        body = lab.encode([page, delta, source])
        atomic("public.json", body)
        data["issues"].append(
            [i, before, normal, current, proof, page, delta, source, len(body)]
        )
        print("issue", i, rev, len(body), flush=True)
        return rev, page, body

    def arrive(case, after):
        view = expect(after)
        event = {"case": case, "arrived": now(), "view": view, "quotes": []}
        events.append(event)
        print(case, event["arrived"], view["mode"], len(view["check"]), flush=True)
        return event

    def consume(event, issue, withdraw=False):
        rev, page, body = issue
        view = event["view"]
        need(
            view["mode"] == "review"
            and view["revision"] == rev
            and view["source"] == json.loads(body)[2]
        )
        items = []

        def valid():
            return (
                consent()
                and (PRIVATE / "public.json").read_bytes() == body
                and now() < page[2]
            )

        for sku in view["check"]:
            if not valid():
                break
            a = now()
            raw = lab.native.wire.request(
                sku, secrets.token_hex(12), min(a + 7000, page[2])
            )
            status, response = v.quote(raw)
            b = now()
            need(status == 200)
            unit, fee, total = lab.native.wire.validate(response, raw, a, b)
            need(unit == {r[0]: r[1] for r in page[4]}[sku] and total <= 100000)
            event["quotes"].append(
                [sku, a, json.loads(response)[7], b, unit, fee, total]
            )
            items.append([sku, total])
            if withdraw:
                atomic("enabled", b"off\n")
        if not items or not valid():
            event["halt"] = now()
            return
        text = lab.content("short5", items)
        ident = screen.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            *text,
            dbus.Array([], signature="s"),
            dbus.Dictionary({"urgency": dbus.Byte(2)}, signature="sv"),
            dbus.Int32(5000),
        )
        try:
            frame = lab.stable(screen, blank)
            at = now()
            need(at < page[2] and all(at < q[1] + 7000 for q in event["quotes"]))
            with Path("/out", event["case"] + ".bgra").open("xb") as out:
                out.write(screen.pixels())
            event["panel"] = [at, text, frame]
        finally:
            screen.close(ident)
        need(lab.stable(screen, frame) == blank)
        seen.update((k, at) for k, _ in items)
        watch()

    def history(job):
        raw = cli("automations", "runs", "--id", job, "--limit", "50")
        need(all(s not in raw for s in ["WX-", "watch.csv", "cap_krw", "since_ms"]))
        doc = json.loads(raw)
        entries = doc["entries"]
        return [
            [r["runAtMs"], r["durationMs"], r["status"], r.get("delivered", False)]
            for r in entries
            if r["jobId"] == job
        ]

    launch = sys.argv[1:] == ["--launch"]
    with gateway() as a:
        created = json.loads(
            cli(
                "automations",
                "create",
                "--every",
                "6s",
                "--name",
                "local-offer",
                "--command-argv",
                json.dumps(["/runtime/node", RUNNER, str(PRIVATE)]),
                "--no-deliver",
                "--json",
            )
        )
        job = created["id"]
        need(
            created["payload"]["kind"] == "command"
            and created["delivery"]["mode"] == "none"
        )
        data["schedule"] = created["schedule"]
        data["openclaw"] = json.loads(Path("/openclaw/package.json").read_text())[
            "version"
        ]
        data["node"] = subprocess.check_output(
            ["/runtime/node", "-v"], text=True
        ).strip()
        first = issue(1)
        consume(arrive("initial", first[0]), first)
        again = arrive("repeated", now())
        need(again["view"]["mode"] == "review" and not again["view"]["check"])
        data["stopRequested"] = now()
    data["stopped"] = now()
    need(a.poll() is not None)
    time.sleep(2.1)
    second = issue(0)
    time.sleep(5.0)

    def immediate():
        data["launcher"] = now()
        p = subprocess.run(
            ["/runtime/node", RUNNER, str(PRIVATE)],
            env=ST,
            check=True,
            capture_output=True,
            timeout=2,
        )
        need(p.stdout == b"NO_REPLY\n" and not p.stderr)
        consume(arrive("restarted", second[0]), second)

    data["restart"] = now()
    with gateway(immediate if launch else None) as b:
        data["listening"] = now()
        data["differentProcess"] = a.pid != b.pid
        if launch:
            overdue = arrive("overdue", events[-1]["view"]["at"])
            need(not overdue["view"]["check"])
        else:
            consume(arrive("restarted", second[0]), second)
        repeat = arrive("recovered", now())
        need(
            repeat["view"]["mode"] == ("hold" if launch else "review")
            and not repeat["view"]["check"]
        )
        third = issue(2)
        consume(arrive("withdraw", third[0]), third, True)
        revoked = arrive("disabled", now())
        need(revoked["view"]["mode"] == "hold")
        broken = json.loads(third[2])
        broken[1][3][0][2] += 1
        atomic("public.json", lab.encode(broken))
        atomic("enabled", b"on\n")
        need(arrive("corrupt", now())["view"]["mode"] == "hold")
        old = json.loads(first[2])
        need(now() >= old[0][2])
        atomic("public.json", first[2])
        need(arrive("expired", now())["view"]["mode"] == "hold")
        time.sleep(0.45)
        jobs = json.loads(cli("automations", "list", "--json"))["jobs"]
        data["sameJob"] = (
            len(jobs) == 1
            and jobs[0]["id"] == job
            and jobs[0]["payload"] == created["payload"]
        )
        data["history"] = history(job)
        data["disabledAt"] = now()
    data["orders"].append(ask("orders")["count"])
    data["requests"] = len(log.read_text().splitlines())
    for i in (1, 0):
        rows = [
            [f"WX-{n}", 99000 - 100 * (n - 101)]
            for n in range(105 + i * 2, 100 + i * 2, -1)
        ]
        data["screens"].append(lab.references(screen, "short5", rows, blank))
    return data


if __name__ == "__main__":
    main()
