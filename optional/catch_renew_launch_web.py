"""Run Woo and WordPress admin through one loopback TLS origin in the offline lab."""

import json
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from . import catch_renew_bulletin_tls as tls
from .woo import runtime


@contextmanager
def gateway(port):
    audit = []

    class Proxy(BaseHTTPRequestHandler):
        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

        def forward(self):
            size = int(self.headers.get("Content-Length", "0"))
            if (
                self.headers["Host"] != tls.HOST
                or not 0 <= size < 16000000
                or not self.path.startswith("/")
                or "Transfer-Encoding" in self.headers
            ):
                self.send_error(400)
                return
            head = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in ("connection", "content-length")
            }
            head.update(Connection="close")
            if self.path.startswith(tls.api.ROOT):
                assert self.path in (tls.api.CATALOG, tls.api.BULLETIN)
                audit.append(
                    [
                        self.command,
                        self.path,
                        size,
                        sorted(k.lower() for k in self.headers),
                    ]
                )
            php = HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                php.request(
                    self.command,
                    self.path,
                    self.rfile.read(size) if size else None,
                    head,
                )
                response = php.getresponse()
                self.send_response_only(response.status)
                for k, v in response.getheaders():
                    if k.lower() not in ("connection", "transfer-encoding"):
                        self.send_header(k, v)
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(response.read())
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                php.close()

        do_GET = do_POST = do_HEAD = forward

    with tls.bridge(0, None), ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as s:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls.CERT, tls.KEY)
        s.socket = ctx.wrap_socket(s.socket, server_side=True)
        thread = Thread(target=s.serve_forever, daemon=True)
        thread.start()
        try:
            yield s.server_port, audit
        finally:
            s.shutdown()
            thread.join()


def setup(dest):
    base = (
        (runtime.HERE / "bootstrap.php")
        .read_text()
        .replace("http://offerwatch.invalid", tls.SITE)
        .replace("'offerwatch.invalid'", "'shop.invalid'")
        .replace(
            "false,'',bin2hex(random_bytes(32))", "false,'',getenv('OW_LAB_LOGIN')"
        )
        .replace(
            "$_SERVER['SERVER_PORT']='80';",
            "$_SERVER['SERVER_PORT']='443'; $_SERVER['HTTPS']='on';",
        )
    )
    hook = "if ($role==='sale_card') {"
    (dest / "bootstrap.php").write_text(
        base.replace(
            hook, "if ($role==='cartlink') require __DIR__.'/store.php';\n" + hook
        )
    )
    native = (
        Path("optional/catch_renew_watchlist_native.php")
        .read_text()
        .replace("http://offerwatch.invalid", tls.SITE)
        .replace("__LAB_COUNT__", "2")
    )
    allowed = "['woocommerce/woocommerce.php']"
    native = native.replace(
        "get_option('active_plugins') !== " + allowed,
        "!in_array(get_option('active_plugins'),["
        + allowed
        + ",['offerwatch-bulletin/offerwatch-bulletin.php','woocommerce/woocommerce.php']],true)",
    )
    reply = "ow_reply([$ids[0], $ids]);"
    native = native.replace(
        reply,
        """update_option('permalink_structure','/%postname%/');
    update_option('woocommerce_onboarding_profile',['completed'=>true]);
    delete_transient('_wc_activation_redirect');
    global $wp_rewrite;
    $wp_rewrite->init();
    flush_rewrite_rules(false);
    """
        + reply,
    )
    (dest / "store.php").write_text(native)
    config = (
        "<?php\n$dir=getenv('OW_LAB');\n"
        + base[
            base.index("define('DB_NAME'") : base.index("define('WP_ENVIRONMENT_TYPE'")
        ]
        + """
    define('FS_METHOD','direct');
    define('WP_ENVIRONMENT_TYPE','local');
    define('DISABLE_WP_CRON',true);
    define('WP_HTTP_BLOCK_EXTERNAL',true);
    define('AUTOMATIC_UPDATER_DISABLED',true);
    define('WP_TEMP_DIR',$dir);
    $_SERVER['HTTPS']='on';
    $_SERVER['SERVER_PORT']='443';
    """
        + base[base.index("foreach (['pre_wp_mail'") : base.index("ob_start();")]
        + "require_once ABSPATH.'wp-settings.php';\n"
    )
    (dest / "wp-config.php").write_text(config)
    (dest / "router.php").write_text("""<?php
    if (PHP_SAPI!=='cli-server'||$_SERVER['HTTP_HOST']!=='shop.invalid') exit;
    $file=parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
    if (is_file(getcwd().$file) || is_dir(getcwd().$file)) return false;
    require getcwd().'/index.php';
    """)


@contextmanager
def store():
    assert tls.private()
    base, exe, php = runtime.binaries()
    php += [
        "-d",
        "memory_limit=512M",
        "-d",
        "display_errors=stderr",
        "-d",
        "sendmail_path=/bin/false",
        "-d",
        "allow_url_fopen=0",
        "-d",
        "post_max_size=32M",
        "-d",
        "upload_max_filesize=16M",
    ]
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="ow-wc-") as tmp:
        dest = Path(tmp)
        runtime.unpack(dest)
        env = runtime.cli_env(dest, base)
        with runtime.database(dest, base, exe, env) as secret:
            password = secrets.token_hex(24)
            env.update(
                OW_DB_PASS=secret,
                OW_SALT=secrets.token_hex(48),
                OW_LAB=tmp,
                OW_LAB_LOGIN=password,
            )
            setup(dest)

            def call(role="cartlink", **kw):
                r = subprocess.run(
                    [*php, dest / "bootstrap.php", role],
                    input=json.dumps(kw),
                    env=env,
                    text=True,
                    cwd=dest,
                    capture_output=True,
                    check=False,
                    timeout=45,
                )
                if r.returncode:
                    raise RuntimeError(
                        role,
                        r.stderr[:300].replace(password, "...").replace(secret, "..."),
                    )
                return json.loads(r.stdout)

            call("install", zone="Asia/Seoul")
            call("activate")
            _, ids = call(action="setup")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            root = dest / "wordpress"
            addr = f"127.0.0.1:{port}"
            with (
                (dest / "http.log").open("wb") as err,
                subprocess.Popen(
                    [*php, "-S", addr, "-t", root, dest / "router.php"],
                    cwd=root,
                    stdout=subprocess.DEVNULL,
                    stderr=err,
                    env={k: v for k, v in env.items() if k != "OW_LAB_LOGIN"},
                ) as server,
            ):
                try:
                    time.sleep(0.15)
                    with gateway(port) as (front, audit):
                        yield (
                            call,
                            {"password": password, "ids": ids, "port": front},
                            audit,
                        )
                except Exception:
                    for line in (
                        (dest / "http.log").read_text(errors="replace").splitlines()
                    ):
                        if "Fatal error" in line:
                            print(
                                line.split("Fatal error")[-1][:180].replace(
                                    secret, "..."
                                ),
                                file=__import__("sys").stderr,
                            )
                    raise
                finally:
                    server.terminate()
                    server.wait(timeout=5)
