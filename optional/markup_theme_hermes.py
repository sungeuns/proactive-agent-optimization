"""Read synthetic Woo pages through a pinned Hermes browser in a private lab."""

import http.client
import importlib.metadata
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

HOST = "127.0.0.1"
MAX_BYTES = 800 * 1024
MAX_WIRE = MAX_BYTES * 6 + 256

# Only the server's numeric loopback URL is substituted. Never put a page's HTML
# or text into browser_exec code. Chromium returns visible text under a fixed CSP.
READ = """
import json, time
url = __LOCAL_URL__
navigation = cdp("Page.navigate", url=url)
if navigation.get("errorText"):
    raise RuntimeError("Failed navigation")
for attempt in range(250):
    if js("location.href") == url and js("document.readyState") == "complete":
        break
    time.sleep(0.01)
else:
    raise RuntimeError("Unexpected document")
print(json.dumps(js("document.body.innerText"),ensure_ascii=False))
"""


def require(condition):
    if not condition:
        raise ValueError("Invalid Hermes lab input or observation")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def parse(line):
    require(0 < len(line) <= MAX_WIRE and line.endswith(b"\n"))
    data = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
    require(type(data) is dict)
    if data.get("stop") is True:
        require(set(data) == {"stop"})
        return None
    require(set(data) == {"mode", "html"} and data["mode"] == "hermes")
    require(isinstance(data["html"], str))
    body = data["html"].encode("utf-8")
    require(0 < len(body) <= MAX_BYTES)
    return body


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        s = self.server
        if self.path != s.route or self.headers.get("Host") != s.authority:
            self.send_error(404)
            return
        s.gets += 1
        if s.gets != 1:
            self.send_error(409)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; sandbox allow-same-origin",
        )
        self.send_header("Content-Length", str(len(s.body)))
        self.end_headers()
        self.wfile.write(s.body)


def observation(reply, gets):
    require(
        isinstance(reply, dict)
        and reply.get("success") is True
        and type(gets) is int
        and gets == 1
    )
    truncated = reply.get("truncated", False)
    require(type(truncated) is bool)
    require(truncated or isinstance(reply.get("output"), str))
    text = "" if truncated else json.loads(reply["output"])
    require(isinstance(text, str))
    return {
        "text": text,
        "extractor": "browser_exec",
        "gets": gets,
        "truncated": truncated,
    }


def emit(data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def serve(browser_exec, s, version):
    s.authority = HOST + ":" + str(s.server_port)
    result = json.loads(browser_exec('print("ready")', timeout_s=20))
    require(result.get("success") is True and result["output"].strip() == "ready")
    emit({"ready": True, "version": version})
    total = 0
    while (body := parse(sys.stdin.buffer.readline(MAX_WIRE + 1))) is not None:
        s.body, s.gets = body, 0
        s.route = f"/product/{total:06d}"
        url = "http://" + s.authority + s.route
        reply = json.loads(
            browser_exec(READ.replace("__LOCAL_URL__", json.dumps(url)), timeout_s=15)
        )
        s.route = None
        emit(observation(reply, s.gets))
        total += 1
    emit({"stopped": True, "gets": total})


def child():
    require(
        os.environ.get("HOME") == "/tmp"
        and os.environ.get("HERMES_HOME") == "/tmp/profile"
    )
    sys.path[:0] = ["/lab", "/lab/code", "/lab/site"]
    from hermes_times import COMMIT, HARNESS
    from tools.browser_use_cli import browser_exec, stop_harness_daemons

    require(importlib.metadata.version("browser-harness") == HARNESS)
    os.environ["BU_CDP_URL"] = "http://127.0.0.1:9321"
    chrome = [
        "/lab/headless/chrome-headless-shell",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-background-networking",
        "--disable-gpu",
        "--no-first-run",
        "--user-data-dir=/tmp/browser",
        "--remote-debugging-port=9321",
        "about:blank",
    ]
    with (
        ThreadingHTTPServer((HOST, 0), Handler) as server,
        subprocess.Popen(
            chrome, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as browser,
    ):
        server.route = None
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            for _ in range(120):
                conn = http.client.HTTPConnection(HOST, 9321, timeout=2)
                try:
                    conn.request("GET", "/json/version")
                    require(
                        json.loads(conn.getresponse().read())["Browser"]
                        == "HeadlessChrome/153.0.8010.12"
                    )
                    break
                except OSError:
                    time.sleep(0.05)
                finally:
                    conn.close()
            else:
                raise RuntimeError("Chromium unavailable")
            serve(browser_exec, server, COMMIT)
        finally:
            stop_harness_daemons()
            browser.terminate()
            server.shutdown()


def launch(source):
    # Keep hermes_times.py unchanged: older measurements bind its exact digest.
    # Only export tracked Python/runtime files, never ~/.hermes or a worktree.
    from . import hermes_times as pinned

    base = Path.home() / ".hermes"
    sites = [
        p
        for p in base.glob(
            "installs/*/environments/*/venv/lib/python3.14/site-packages"
        )
        if (p / f"browser_harness-{pinned.HARNESS}.dist-info").is_dir()
    ]
    if not sites:
        raise RuntimeError("Local Hermes browser harness unavailable")
    site = max(sites, key=lambda p: p.stat().st_mtime)
    runtime = (site.parents[2] / "bin/python").resolve().parents[1]
    headless = (
        Path.home()
        / ".cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64"
    )
    with (
        subprocess.Popen(
            [
                "git",
                "archive",
                pinned.COMMIT,
                "*.py",
                "hermes_cli/process_supervisor.sh",
            ],
            cwd=base / "hermes-agent",
            stdout=subprocess.PIPE,
        ) as proc,
        tarfile.open(fileobj=proc.stdout, mode="r|") as tar,
    ):
        for item in tar:
            if (
                item.isfile()
                and item.name.endswith((".py", ".sh"))
                and not item.name.startswith(
                    ("tests/", "scripts/", "skills/", "evals/")
                )
            ):
                tar.extract(item, source, filter="data")
    require(proc.returncode == 0)
    cmd = [
        "bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for host, target in [
        ("/usr", "/usr"),
        (runtime, "/lab/python"),
        (source, "/lab/code"),
        (site, "/lab/site"),
        (headless, "/lab/headless"),
        (Path(pinned.__file__).resolve(), "/lab/hermes_times.py"),
        (Path(__file__).resolve(), "/lab/run.py"),
    ]:
        cmd.extend(["--ro-bind", str(host), target])
    for key, value in {
        "HOME": "/tmp",
        "HERMES_HOME": "/tmp/profile",
        "PATH": "/lab/python/bin:/usr/bin",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "ANONYMIZED_TELEMETRY": "false",
    }.items():
        cmd.extend(["--setenv", key, value])
    subprocess.run(
        cmd
        + ["--chdir", "/tmp", "--", "/lab/python/bin/python3", "-IB", "/lab/run.py"],
        check=True,
    )


def main():
    with tempfile.TemporaryDirectory() as temp:
        launch(Path(temp))


if __name__ == "__main__":
    if __file__ == "/lab/run.py":
        child()
    else:
        main()
