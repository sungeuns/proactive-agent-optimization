"""Real Woo sale deadlines. Only invoked inside the isolated bell sandbox."""

import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_bell as api

from . import catch_renew_command_live as oc
from .catch_renew_bell_agent import DIR, now

lab = oc.lab
wire = lab.native.wire
need = api.require
OUT = Path("/out")
INTERVAL = 11500


def wait(t):
    time.sleep(max(0, (t - now()) / 1000))


def setup(folder):
    lab.lab.trial.prepare(folder)
    base = folder / "bootstrap.php"
    anchor = "ow_reply(ow_fixture($role,$input));"
    s = base.read_text()
    need(s.count(anchor) == 1)
    base.write_text(
        s.replace(anchor, "if ($role==='bell') require __DIR__.'/bell.php';\n" + anchor)
    )
    (folder / "bell.php").write_bytes(
        Path(__file__).with_name("catch_renew_bell.php").read_bytes()
    )


def quote(v, k, deadline):
    start = now()
    raw = wire.request(k, secrets.token_hex(12), min(start + 7000, deadline))
    code, got = v.quote(raw)
    end = now()
    need(code == 200)
    return [k, start, json.loads(got)[7], end, *wire.validate(got, raw, start, end)]


def bootstrap():
    need(Path.cwd() == Path("/lab") and [n for _, n in socket.if_nameindex()] == ["lo"])
    os.umask(0o077)
    DIR.mkdir(parents=True)
    oc.CONF.write_text(
        json.dumps(
            {
                "gateway": {
                    "mode": "local",
                    "port": oc.PORT,
                    "auth": {"mode": "token", "token": secrets.token_hex(24)},
                    "controlUi": {"enabled": False},
                },
                "plugins": {"enabled": False},
                "agents": {
                    "defaults": {
                        "workspace": str(oc.HOME / "working"),
                        "heartbeat": {"every": "0m"},
                    }
                },
            }
        )
    )


@contextmanager
def origin():
    pages = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path not in pages:
                self.send_error(404)
                return
            data, release, trace = pages[self.path]
            start = now()
            wait(release)
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Type", "text/html")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            trace.append([self.path, start, now(), len(data)])
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield pages, server.server_port
        finally:
            server.shutdown()
            t.join(2)


def fixture(stack):
    temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    setup(temp)
    stack.enter_context(patch.object(lab.lab.trial.rt, "HERE", temp))
    stack.enter_context(patch.object(wire, "ITEMS", tuple(api.NAMES)))
    ask, ids, port, key, log = stack.enter_context(lab.native.store())
    route = log.parent / "quote_route.php"
    s = route.read_text()
    need(s.count("WX-10[1-8]") == 1)
    route.write_text(s.replace("WX-10[1-8]", "WX-1(0[1-9]|1[0-6])"))

    def phase(which, end, mask=0):
        return ask("bell", op=which, until=end // 1000, mask=mask)

    baseline = phase("reset", now() + 120000)
    verify = lab.native.Verifier({**ids, **{k: None for k in api.NAMES[8:]}}, port, key)
    need(len(baseline[-1]) == 16)
    print("setup", quote(verify, api.NAMES[-1], now() + 7000), flush=True)
    return ask, phase, verify, log


def masks():
    order = [(7 * j + 5) % 16 for j in range(16)]
    return [1 << ((5 * j + 3) % 16) for j in range(16)] + [
        sum(1 << k for k in order[:n]) for n in (4, 8, 12, 16, 0, 16, 4, 4)
    ]


def show(s, k, total):
    import dbus

    return s.notify.Notify(
        "OfferWatch",
        dbus.UInt32(0),
        "",
        "OfferWatch   ·   " + k,
        f"배송 포함   {total:,}원",
        dbus.Array([], signature="s"),
        dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
        dbus.Int32(3200),
    )


def run(probe):
    bootstrap()
    with ExitStack() as stack:
        ask, phase, v, log = fixture(stack)
        pages, port = stack.enter_context(origin())
        screens = {m: stack.enter_context(lab.nd.desktop()) for m in api.AGENTS}
        blank = {m: s.snapshot() for m, s in screens.items()}
        need(len(set(blank.values())) == 1)
        result = {
            "versions": ask("versions"),
            "before": ask("orders")["count"],
            "cases": [],
            "blank": blank["plain"],
            "openclaw": json.loads(Path("/openclaw/package.json").read_text())[
                "version"
            ],
        }
        with oc.gateway():
            cmd = ["/usr/bin/python3", "-B", "-m", "optional.catch_renew_bell_agent"]
            installed = json.loads(
                oc.cli(
                    "automations",
                    "create",
                    "--every",
                    str(INTERVAL) + "ms",
                    "--name",
                    "price-trial",
                    "--command-argv",
                    json.dumps(cmd),
                    "--command-cwd",
                    "/tmp/home",
                    "--command-env",
                    "PYTHONPATH=/lab",
                    "--no-deliver",
                    "--json",
                )
            )
            job = installed["id"]
            need(
                installed["payload"]["kind"] == "command"
                and installed["delivery"]["mode"] == "none"
            )
            schedule = installed["schedule"]
            need(schedule["everyMs"] == INTERVAL)
            result["schedule"] = schedule
            runlist = [0, 23] if probe else range(24)
            for slot, j in enumerate(runlist, 1):
                due = schedule["anchorMs"] + INTERVAL * slot
                until = (due + 4900) // 1000 * 1000
                mask = masks()[j]
                wait(due - 5250)
                since = now()
                start = phase("reset", until, 65535 if j == 21 else 0)
                wait(due - 3700)
                mid = phase("regular", until, mask)
                wait(due - 2100)
                deal = phase("deal", until)
                read = phase("read", until)
                rows = [[k, p, end, s, a] for k, p, on, _, end, s, a in read[-1]]
                need(all(r[2] and r[4] == until for r in read[-1]))
                release = until - 650 if j == 23 else now()
                trace = []
                for lane in api.MODES:
                    pages["/" + lane] = (
                        api.document(rows, lane).encode(),
                        release,
                        trace,
                    )
                tmp = DIR / "input"
                tmp.write_bytes(
                    wire.encode([j, port, since, j != 22, [x[1] for x in mid[-1]]])
                )
                tm = now()
                tmp.replace(DIR / "private")
                print("armed", j, tm - due, flush=True)
                while now() < until and not (DIR / str(j)).is_file():
                    time.sleep(0.012)
                if not (DIR / str(j)).is_file():
                    jobstate = json.loads(oc.cli("automations", "list", "--json"))[
                        "jobs"
                    ][0]["state"]
                    raise RuntimeError(str(jobstate)[:650])
                report = json.loads((DIR / str(j)).read_bytes())
                quotes = {}
                for n in range(5):
                    m = api.AGENTS[(n + j) % 5]
                    picked = report[2][m]
                    if picked:
                        q = quote(v, picked[0], until)
                        need(q[-1] <= 100000)
                        quotes[m] = q
                frames = display(screens, blank, quotes, until, j)
                wait(until + 1080)
                post = phase("read", until)
                late = quote(v, api.NAMES[(5 * j + 3) % 16], now() + 7000)
                case = [
                    j,
                    due,
                    until,
                    since,
                    tm,
                    start,
                    mid,
                    deal,
                    read,
                    release,
                    trace,
                    report,
                    quotes,
                    frames,
                    post,
                    late,
                ]
                result["cases"].append(case)
                (OUT / f"{j}.json").write_bytes(wire.encode(case))
                print(
                    "trial",
                    j,
                    report[0] - due,
                    report[1] - due,
                    report[2],
                    len(frames),
                    late[-1],
                    flush=True,
                )
            (DIR / "private").unlink()
            raw = oc.cli("automations", "runs", "--id", job, "--limit", "50")
            need("WX-" not in raw)
            result["runs"] = [
                [r["runAtMs"], r["durationMs"], r["status"], r.get("delivered", False)]
                for r in json.loads(raw)["entries"]
                if r["jobId"] == job
            ]
        result["requests"] = len(log.read_text().splitlines())
        result["after"] = ask("orders")["count"]
        result["references"] = refs(screens["plain"], result["blank"])
        (OUT / "trial.json").write_bytes(wire.encode(result))
        print("done", len(result["runs"]), result["requests"], flush=True)


def display(screens, blank, quotes, until, j):
    need(not quotes or now() < until - 1400)
    ids = {}
    frames = {}
    try:
        for m, q in quotes.items():
            s = screens[m]
            need(s.snapshot() == blank[m] and now() < until - 1400)
            frames[m] = [now(), []]
            ids[m] = show(s, q[0], q[-1])
        end = min(now() + 2800, until - 420)
        while now() < end and ids:
            for m in ids:
                s = screens[m]
                key = s.snapshot()
                at = now()
                runs = frames[m][1]
                if not runs or runs[-1][0] != key:
                    runs.append([key, at, at, 1, 0])
                else:
                    r = runs[-1]
                    r[4] = max(r[4], at - r[2])
                    r[2] = at
                    r[3] += 1
            if all(
                f[1][-1][0] != blank[key] and f[1][-1][2] - f[1][-1][1] >= 1100
                for key, f in frames.items()
            ):
                break
            time.sleep(0.008)
        for m in ids:
            if j < 2 or j in (17, 21):
                (OUT / f"{j}-{m}.bgra").write_bytes(screens[m].pixels())
    finally:
        for m, num in ids.items():
            screens[m].close(num)
    for m in ids:
        need(lab.stable(screens[m], None) == blank[m])
        frames[m].append(now())
    wait(until - 130)
    for m, s in screens.items():
        need(s.snapshot() == blank[m] and now() < until)
        if m in frames:
            frames[m].append(now())
    return frames


def refs(s, blank):
    def draw(k, p):
        num = show(s, k, p)
        try:
            key = lab.stable(s, blank)
        finally:
            s.close(num)
        need(lab.stable(s, key) == blank)
        return key

    result = {}
    for i, k in enumerate(api.NAMES):
        p = 99000 - 100 * i
        result[k] = [
            draw(k, p),
            draw(k[:-1] + str((int(k[-1]) + 1) % 10), p),
            draw(k, p + 1),
        ]
    return result


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
