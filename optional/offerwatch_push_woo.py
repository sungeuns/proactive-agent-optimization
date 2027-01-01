"""Run an isolated WordPress store with a signed POST and WP REST read on loopback.

Launch with python3 -B -S -m optional.offerwatch_push_woo. The first JSON line
provides url, secret and token. Only the literal IPv4 loopback webhook is allowed.
Optional price and stock fields set the initial product before plugin activation
(defaults to 800000 KRW and in stock). Reply with the local quote URL and
product_id. Each update sets price, stock or both in one save. {"stop": true}
or EOF stops and removes the private lab.
"""

import json
import re
import sys
import tempfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

PLUGIN = (
    Path(__file__).resolve().parents[1]
    / "woocommerce/offerwatch-push/offerwatch-push.php"
)
ROUTE = "/wp-json/offerwatch/v1/quote"

CONFIG = """
if ($role==='push') {
    define('OW_PUSH_FIXTURE',true);
    define('WP_ACCESSIBLE_HOSTS','127.0.0.1');
    define('OFFERWATCH_PRODUCT_ID',$input['id'] ?? 0);
    define('OFFERWATCH_WEBHOOK_SECRET',$input['secret']);
    define('OFFERWATCH_READ_TOKEN',$input['token']);
    define('OFFERWATCH_WEBHOOK_URL','https://receiver.invalid/webhooks/woocommerce');
    $_SERVER['HTTPS']='on';
}
"""


def valid_update(fields):
    return (
        type(fields) is dict
        and bool(fields)
        and fields.keys() <= {"price", "stock"}
        and (
            "price" not in fields
            or (type(fields["price"]) is int and 1 <= fields["price"] <= 999999999)
        )
        and ("stock" not in fields or type(fields["stock"]) is bool)
    )


def valid(config):
    required = {"url", "secret", "token"}
    if not isinstance(config, dict) or not required <= config.keys():
        return False
    initial = {k: v for k, v in config.items() if k not in required}
    if initial and not valid_update(initial):
        return False
    url = config["url"]
    if not isinstance(url, str) or not re.fullmatch(
        r"http://127\.0\.0\.1:[1-9][0-9]{0,4}/webhooks/woocommerce", url
    ):
        return False
    if not 1024 <= int(url.split(":")[2].split("/")[0]) <= 65535:
        return False
    return config["secret"] != config["token"] and all(
        isinstance(config[key], str) and re.fullmatch("[!-~]{32,256}", config[key])
        for key in ("secret", "token")
    )


@contextmanager
def shop(config):
    if not valid(config):
        raise ValueError("Use synthetic credentials and an unprivileged loopback URL")
    from .woo import runtime

    source = (runtime.HERE / "bootstrap.php").read_text()
    before = "define('WP_HTTP_BLOCK_EXTERNAL',true);"
    after = "if ($role==='store_return')"
    if source.count(before) != 1 or source.count(after) != 1:
        raise RuntimeError("Review the local WP bootstrap")
    source = source.replace(before, CONFIG + before).replace(
        after, "if ($role==='push') require __DIR__.'/push.php';\n" + after
    )

    # A WordPress tree and its database can exceed the shared /tmp quota.
    # Keep the existing bootstrap's .../tmp/ow-wc-* guard and private socket.
    def working_dir(*, prefix, dir):
        location = Path(tmp) / "tmp"
        # Linux limits a Unix socket's pathname to 107 bytes.
        if len(bytes(location / (prefix + "XXXXXXXX") / "store.sock")) > 107:
            location = Path(dir)
        return tempfile.TemporaryDirectory(prefix=prefix, dir=location)

    with (
        tempfile.TemporaryDirectory(dir=runtime.LAB.parent, prefix="h") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(
            runtime,
            "tempfile",
            SimpleNamespace(TemporaryDirectory=working_dir),
        ),
    ):
        (runtime.HERE / "tmp").mkdir(mode=0o700)
        (runtime.HERE / "bootstrap.php").write_text(source)
        (runtime.HERE / "offerwatch-push.php").write_bytes(PLUGIN.read_bytes())
        (runtime.HERE / "push.php").write_bytes(
            Path(__file__).with_name("offerwatch_push_woo_lab.php").read_bytes()
        )
        with runtime.store(bytecode=True) as ask:
            product = ask("push", op="setup", **config)["id"]
            if type(product) is not int or product <= 0:
                raise ValueError("Expected a new product")
            settings = {k: config[k] for k in ("url", "secret", "token")}
            settings["id"] = product

            class Reader(BaseHTTPRequestHandler):
                timeout = 8

                def log_message(self, *args):
                    pass

                def do_GET(self):
                    headers = self.headers.get_all("X-OfferWatch-Token", [])
                    if self.path != ROUTE or len(headers) > 1:
                        self.send_error(404)
                        return
                    reply = ask(
                        "push",
                        op="read",
                        presented=headers[0] if headers else "",
                        **settings,
                    )
                    body = json.dumps(reply["body"], separators=(",", ":")).encode()
                    self.send_response(reply["status"])
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Cache-Control", "private, no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            def change(command):
                if not valid_update(command):
                    raise ValueError("Invalid synthetic product update")
                return ask("push", op="set", **command, **settings)

            with HTTPServer(("127.0.0.1", 0), Reader) as server:
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    yield (
                        {
                            "url": f"http://127.0.0.1:{server.server_port}{ROUTE}",
                            "product_id": str(product),
                        },
                        change,
                    )
                finally:
                    server.shutdown()
                    worker.join()


def main():
    config = json.loads(sys.stdin.buffer.readline(4096))
    with shop(config) as (info, change):
        print(json.dumps(info), flush=True)
        while line := sys.stdin.buffer.readline(512):
            command = json.loads(line)
            if command == {"stop": True}:
                return
            print(json.dumps(change(command)), flush=True)


if __name__ == "__main__":
    main()
