"""Measure a normal plugin upload, public link and opt-in from an isolated browser."""

import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_bulletin as api

from . import catch_renew_bulletin_kit as prior
from . import catch_renew_bulletin_tls as tls
from . import catch_renew_launch_source as src
from . import catch_renew_launch_web as web


def visit(setup, audit, call, smoke):
    upgrade = "--upgrade" in sys.argv
    seller = src.seller()
    Path("/tmp", src.SHOP).write_bytes(seller)
    if upgrade:
        Path("/tmp/old.zip").write_bytes(prior.seller())
    os.environ["SSL_CERT_FILE"] = tls.CERT
    api.wire.connect = tls.route(setup["port"])

    def public():
        page = api.read(lambda path: api.transport(tls.SITE, path), api.CATALOG)
        return list(page.items)

    with subprocess.Popen(
        ["/runtime/node", "optional/catch_renew_launch_browser.cjs"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as ui:
        try:

            def step(obj=None):
                print(json.dumps(obj or {}), file=ui.stdin, flush=True)
                line = ui.stdout.readline()
                if not line:
                    raise RuntimeError("browser step failed")
                return json.loads(line)

            first = step(dict(**setup, zip=src.SHOP, upgrade=upgrade))
            assert not first["before"] and not public()
            row = step()
            pid = setup["ids"][0]
            assert (
                row["link"] == tls.SITE + api.CATALOG + f"#offerwatch={pid}.CL-01"
                and row["other"] is None
            )
            assert public() == [pid]
            result = {} if smoke else measure(call, setup, row["link"])
            last = step()
            assert last["after"] is None and not public()
            assert ui.wait(12) == 0
            result.update(
                zip_sha256=sha256(seller).hexdigest(),
                versions=call("versions"),
                ui=[first, row, last],
                audit=audit,
            )
            return result
        finally:
            if ui.poll() is None:
                ui.terminate()


CASES = (
    "scheduled",
    "fee",
    "cancel",
    "lower",
    "sold",
    "hidden",
    "withdraw",
    "surprise",
    "reveal",
)
LANES = ("manual", "link", "json30", "html30", "fixed30")


def trial(call, link, case, screens):
    from concurrent.futures import ThreadPoolExecutor
    from tempfile import TemporaryDirectory
    from time import sleep, time

    from tools import offerwatch_renew_bulletin_cli as previous
    from tools import offerwatch_renew_launch as app

    pid = app.decode(link)[1]
    late = case in ("surprise", "reveal")
    call(action="terms", sale=None, stock=7, shipping=5000, status="publish")
    start = int(time()) + (37 if case == "reveal" else 5)
    end = start + 3

    def schedule():
        call(action="terms", sale=95000, start=start, end=end)

    if not late:
        schedule()
    records = {k: {"reads": [], "events": []} for k in screens}

    def worker(lane, screen):
        log = records[lane]

        def fetch(path):
            sent = tls.ms()
            page = api.transport(tls.SITE, api.CATALOG if lane == "html30" else path)
            if lane == "html30":
                # Mechanism control, same public fields in a rendered table.
                page = tls.unpack(
                    tls.render(
                        {
                            "at": page.at,
                            "items": list(page.items.values()),
                            "next": page.next,
                        }
                    )
                )
            if lane == "fixed30":
                page = page._replace(next=None)
            log["reads"].append(
                [
                    sent,
                    tls.ms(),
                    path.split("/")[-1],
                    page.at,
                    page.next,
                    len(page.items),
                ]
            )
            return page

        def emit(event):
            log["events"].append([tls.ms(), event])

        with TemporaryDirectory() as tmp:

            def display(item, deadline):
                return api.wire.desktop(item, deadline, screen.env)

            log["path"] = tmp
            args = ["--state", tmp]
            limit = 3 if case == "reveal" and lane in ("json30", "html30") else 2
            # Stop only when the next scheduled read is outside the recording.
            if (late and (case == "surprise" or lane in ("manual", "link"))) or (
                lane == "fixed30" and case not in ("reveal", "withdraw")
            ):
                limit = 1
            if lane == "manual":
                for opts in (
                    [
                        "add",
                        tls.SITE,
                        "--id",
                        str(pid),
                        "--sku",
                        "CL-01",
                        "--budget",
                        "100000",
                        "--hours",
                        "24",
                    ],
                    ["follow", tls.SITE, "--notify"],
                ):
                    previous.execute(
                        previous.parser().parse_args(opts + args),
                        fetch,
                        display,
                        emit,
                        limit=limit,
                    )
            else:
                opts = [
                    "watch",
                    link,
                    "--budget",
                    "100000",
                    "--hours",
                    "24",
                    "--notify",
                    "--seconds",
                    "300" if lane == "link" else "30",
                    *args,
                ]
                app.execute(
                    app.parser().parse_args(opts), fetch, emit, display, limit=limit
                )

    change = {
        "cancel": {"sale": None},
        "fee": {"shipping": 5001},
        "lower": {"sale": 94000},
        "sold": {"stock": 0},
        "hidden": {"status": "draft"},
    }
    frames = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(worker, k, s) for k, s in screens.items()]
        while not all(len(r["events"]) >= 2 for r in records.values()):
            for f in jobs:
                if f.done():
                    f.result()
            assert time() < start - 1.6
            sleep(0.01)

        def update():
            t = tls.ms()
            if late:
                schedule()
            if case in change:
                call(action="terms", **change[case])
            if case == "withdraw":
                for log in records.values():
                    with api.dbops.state(log["path"], tls.SITE) as db:
                        log["withdraw"] = api.dbops.remove(db, pid)
            return [t, tls.ms()]

        change_log = update()
        while time() < end + 0.5:
            frames.append([tls.ms(), *[screen.state() for screen in screens.values()]])
            sleep(0.032 if time() >= start - 0.7 else 0.068)
        for f in jobs:
            f.result()
    for r in records.values():
        r.pop("path", None)
    return {
        "case": case,
        "change": change_log,
        "start": start,
        "end": end,
        "logs": records,
        "frames": frames,
    }


def measure(call, setup, link):
    from contextlib import ExitStack

    from tools import offerwatch_renew_launch as app

    from . import native_display as nd
    from .catch_renew_watchlist_live import calibrate

    status = []
    for task in (["check", tls.SITE], ["inspect", link]):
        assert app.execute(app.parser().parse_args(task), output=status.append) == 0
    with ExitStack() as stack:
        screens = {k: stack.enter_context(nd.desktop()) for k in LANES}
        templates = [calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = [trial(call, link, c, screens) for c in CASES]
        return {
            "rows": rows,
            "templates": templates[0],
            "pixels": screens["link"].templates,
            "checks": status,
        }


def main():
    assert tls.private()
    with web.store() as (call, setup, audit):
        print(
            json.dumps(
                visit(setup, audit, call, "--smoke" in sys.argv), separators=(",", ":")
            )
        )


if __name__ == "__main__":
    main()
