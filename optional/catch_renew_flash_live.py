"""One guest WordPress site, independent display servers and three GETs per watch."""

import json
import re
import ssl
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from tools import offerwatch_renew_bulletin as api
from tools.offerwatch_renew_switchboard_server import stamp

from . import catch_renew_bulletin_tls as tls
from . import catch_renew_launch_source as src
from . import catch_renew_launch_web as web
from . import native_display as nd
from .catch_renew_watchlist_live import calibrate, wait

folder = Path("/tmp/change")
html_path = "/?post_type=product&p=10"
original = web.setup


eligible = Path("/tmp/eligible")


def setup(dest):
    original(dest)
    controls = dest / "store.php"
    txt = controls.read_text()
    reply = "    ow_reply($selected);"
    assert txt.count(reply) == 1
    controls.write_text(
        txt.replace(
            reply,
            """    if (!empty($input['cancel'])) {
        $p->set_sale_price('');
        $p->set_date_on_sale_from(null);
        $p->set_date_on_sale_to(null);
        wl_require($p->save());
    }
"""
            + reply,
        )
    )
    folder.mkdir(mode=0o700)
    mu = dest / "wordpress/wp-content/mu-plugins"
    mu.mkdir(exist_ok=True)
    if sys.argv[1] == "filter":
        eligible.mkdir(mode=0o700)
        (mu / "zqualify.php").write_bytes(
            Path("optional/catch_renew_flash_filter.php").read_bytes()
        )
    (mu / "seller.php").write_bytes(
        b"<?php add_filter('redirect_canonical','__return_false');define('OFFERWATCH_BULLETIN_IDS',[10]);define('OFFERWATCH_SWITCHBOARD_DIR','/tmp/change');\n"
        + src.source()[5:]
        + Path("tools/offerwatch_renew_switchboard_woo.php").read_bytes()[5:]
    )


def read(port, path):
    conn = HTTPSConnection(
        tls.HOST, timeout=16, context=ssl.create_default_context(cafile=tls.CERT)
    )
    conn._create_connection = tls.route(port)
    try:
        conn.request(
            "GET", path, headers={"Cache-Control": "no-cache", "Connection": "close"}
        )
        res = conn.getresponse()
        assert res.status == 200, (res.status, res.getheader("Location"))
        blob = res.read(1024 * 1024)
        assert 0 < len(blob) < 1024 * 1024
        return blob
    finally:
        conn.close()


LANES = ("fixed_html", "fixed_json", "wake_html", "wake_json")
PATH = "/change"
GROUPS = {
    "filter": [("noise", 2), ("noise", 5), ("5", 5), ("sold", 2), ("update", 2)],
    "offers": [(str(p), p) for p in (5, 2, 4, 1, 6, 3)],
    "edges": [
        (k, 2) for k in ("sold", "cancel", "over", "update", "withdraw", "noise")
    ],
}
ms = tls.ms


@contextmanager
def channel():
    target = eligible if eligible.exists() else folder

    class Pulse(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            assert self.path == PATH and self.headers["Host"] == tls.HOST
            before = stamp(target)
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "1")
            self.end_headers()
            until = time.monotonic() + (7.75 if eligible.exists() else 14)
            n = 0
            while stamp(target) == before and time.monotonic() < until:
                n += 1
                time.sleep(0.02)
            self.server.history.append([ms(), n])
            self.wfile.write(b"1" if stamp(target) != before else b"0")

    with ThreadingHTTPServer(("127.0.0.1", 0), Pulse) as s:
        s.history = []
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls.CERT, tls.KEY)
        s.socket = ctx.wrap_socket(s.socket, server_side=True)
        th = Thread(target=s.serve_forever, daemon=True)
        th.start()
        try:
            yield s
        finally:
            s.shutdown()
            th.join()


def page_from_html(raw, at, start):
    # This laboratory adapter knows one theme, fixed shipping and exact sale window.
    body = (
        raw.decode()
        .split("<body ", 1)[1]
        .split('data-block-name="woocommerce/product-template"', 1)[0]
    )
    assert "postid-10 " in body and re.search(
        r'<span class="sku"\s*>CL-01</span>', body
    )
    stock = re.findall(r'<p class="stock (in-stock|out-of-stock)">', body)
    assert len(stock) == 1, stock
    prices = [
        int(p.replace(",", "")) for p in re.findall(r"</span>([0-9,]+)</bdi>", body)
    ]
    assert prices and prices[0] == 120000 and len(prices) <= 2, prices
    live = prices[-1]
    sale = len(prices) == 2 and start <= at < start + 3
    terms = (live, start, start + 3) if sale else (None,) * 3
    item = api.wire.Item(10, "CL-01", 120000, live, 5000, stock == ["in-stock"], *terms)
    return api.Page(at, {10: item}, None, False)


def run(call, site, server, screens, case, phase):
    call(action="terms", sale=None, stock=7)
    version = stamp(folder)
    assert version
    port = site["port"]
    records = {lane: {"gets": []} for lane in LANES}
    server.history.clear()
    if eligible.exists():
        (eligible / "cost").write_text("")

    def request(lane, path):
        sent = ms()
        blob = read(server.server_port if path == PATH else port, path)
        records[lane]["gets"].append([path, sent, ms(), len(blob)])
        return sent, blob

    with tempfile.TemporaryDirectory() as home:
        for lane, record in records.items():
            with api.dbops.state(Path(home) / lane, tls.SITE) as db:
                sent, raw = request(lane, api.CATALOG)
                page = api.parse(raw, api.CATALOG)
                assert page.next is None and len(page.items) == 1
                now = time.time()
                api.wire.fresh(sent / 1000, page.at, now)
                api.enroll(
                    db,
                    [{"id": 10, "sku": "CL-01", "budget": 100000, "hours": 24}],
                    page,
                    now,
                )
                record["consent"] = ms()
                if case == "withdraw":
                    assert api.dbops.remove(db, 10) == 1
                    record["removed"] = ms()
        base = int(time.time() + 1.1)
        start = base + phase
        end = start + 3

        def worker(lane):
            record = records[lane]
            wake = lane.startswith("wake")
            html = lane.endswith("html")
            with api.dbops.state(Path(home) / lane, tls.SITE) as db:
                if wake:
                    _, token = request(lane, PATH)
                    assert token in (b"1", b"0")
                    if eligible.exists():
                        record["notified"] = token == b"1"
                    else:
                        assert token == b"1"
                for due in [None] if wake else [base + 3.5, base + 9.5]:
                    if due:
                        wait(due)
                    sent, raw = request(lane, html_path if html else api.BULLETIN)
                    result = (
                        page_from_html(raw, sent // 1000, start)
                        if html
                        else api.parse(raw, api.BULLETIN)
                    )
                    now = time.time()
                    found = api.dbops.decide(
                        db, sent / 1000, (result.at, result.items), now
                    )
                    record["gets"][-1].extend(
                        [result.at, list(result.items.values()), ms()]
                    )
                    for item, deadline in found:
                        assert "submit" not in record
                        ok = api.wire.desktop(item, deadline, screens[lane].env)
                        record["submit"] = [
                            ms(),
                            item.id,
                            item.sku,
                            item.total,
                            deadline,
                            ok,
                        ]

        def mutate():
            changes = []

            def apply(**terms):
                when = ms()
                call(action="terms", **terms)
                assert stamp(folder) != version
                changes.append([when, ms(), terms])

            if case == "noise":
                wait(base + 0.1)
                apply(stock=6)
            wait(start + 0.01)
            if case == "update":
                apply(stock=6)
            else:
                apply(
                    sale=95001 if case == "over" else 95000,
                    stock=0 if case == "sold" else 7,
                    start=start,
                    end=end,
                    cancel=case == "cancel",
                )
            return changes

        frames = []
        with ThreadPoolExecutor(max_workers=5) as pool:
            jobs = [pool.submit(worker, k) for k in LANES]
            action = pool.submit(mutate)
            while time.time() < base + 10.45:
                frames.append([ms(), *[s.state() for s in screens.values()]])
                time.sleep(0.036)
            for job in jobs:
                job.result()
            changes = action.result()
    print(
        case,
        [k for k, v in records.items() if "submit" in v],
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "base": base,
        "phase": phase,
        "requests": records,
        "changes": changes,
        "wake": server.history.copy(),
        "frames": frames,
        **(
            {
                "cost": [
                    json.loads(l) for l in (eligible / "cost").read_text().splitlines()
                ]
            }
            if eligible.exists()
            else {}
        ),
    }


def main():
    assert tls.private()
    mode = sys.argv[1]
    with (
        patch.object(web, "setup", setup),
        web.store() as (call, site, audit),
        channel() as server,
        ExitStack() as stack,
    ):
        assert site["ids"] == [10, 11]
        screens = {k: stack.enter_context(nd.desktop()) for k in LANES}
        templates = [calibrate(s) for s in screens.values()]
        assert all(t == templates[0] for t in templates)
        rows = [run(call, site, server, screens, c, p) for c, p in GROUPS[mode]]
        print(
            json.dumps(
                {
                    "templates": templates[0],
                    "pixels": screens[LANES[0]].templates,
                    "versions": call("versions"),
                    "rows": rows,
                    "audit": audit,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
