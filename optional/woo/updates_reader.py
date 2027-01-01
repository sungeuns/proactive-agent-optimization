"""Local watch adapter for durable article scans. Receives no fixture clock."""

import hashlib
import json
import re
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from tools.offer_updates import (
    HEAD,
    MIME,
    MODES,
    RSS,
    alternate,
    feed,
    listing,
    notice,
    path,
)

from .fresh_buyer import KEYS, emit
from .prices import require
from .probe import ROOT
from .zone_reader import sessions

BINARY = ROOT / "artifacts/feed-tools/bin/blogwatcher"
LANES = dict(zip(KEYS, (*MODES, "body"), strict=True))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") != self.server.netloc:
            self.send_error(400)
            return
        kind, raw = self.server.pages.get(self.path, ("text/plain", ""))
        result = 200 if raw else 404
        body = raw.encode()
        self.server.log.append([self.path, result, len(body)])
        self.send_response(result)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def local():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.netloc = "127.0.0.1:" + str(server.server_port)
        server.base = "http://" + server.netloc + "/"
        server.pages = {}
        server.log = []
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=2)


def publish(server, row, original, noise="", competing=False):
    root = server.base
    first = alternate("/news.xml", RSS) if competing else ""
    base = server.pages
    base["/news.xml"] = RSS, feed(root, [original], "product")
    base["/product.html"] = MIME, listing(root, row, "plain")
    page = notice(row, root + "product.html")
    require(
        base.setdefault("/" + path(row), (MIME, page)) == (MIME, page),
        "Reused notice with a different payload",
    )
    for key, mode in LANES.items():
        body = listing(
            root,
            row,
            "plain" if mode == "body" else mode,
            noise=noise,
            first=first,
        )
        base[f"/{key}/"] = MIME, body
        if mode in HEAD:
            name = "atom.xml" if mode == "atom" else "rss.xml"
            base[f"/{key}/{name}"] = HEAD[mode], feed(root, [row], mode)


def cli(home, *args):
    return subprocess.run(
        [BINARY, *args],
        check=True,
        cwd=home,
        env={"HOME": str(home), "NO_COLOR": "1"},
        capture_output=True,
        text=True,
        timeout=6,
    ).stdout


def scan(
    home,
    base,
    key,
    add=False,
    *,
    source=None,
    explicit="",
    canonical=None,
    multiple=False,
):
    parts = urlsplit(base)
    if (
        parts.hostname != "127.0.0.1"
        or not parts.port
        or base != f"http://127.0.0.1:{parts.port}/"
    ):
        raise ValueError("Use only the ephemeral local server")
    if (source or LANES[key]) == "body":
        conn = HTTPConnection("127.0.0.1", parts.port, timeout=2)
        try:
            conn.request("GET", f"/{key}/")
            response = conn.getresponse()
            require(response.status == 200, "Missing control page")
            fingerprint = hashlib.sha256(response.read()).hexdigest()
        finally:
            conn.close()
        previous = home / "prior"
        changed = add or previous.read_text() != fingerprint
        previous.write_text(fingerprint)
        return {"source": "body", "new": int(changed), "seen": fingerprint}
    if add:
        require(explicit in ("", "rss.xml", "atom.xml"), "Unexpected discovery path")
        flags = ["--feed-url", base + key + "/" + explicit] if explicit else []
        cli(
            home,
            "add",
            "watch",
            base + key + "/",
            "--scrape-selector",
            "article h2 a",
            *flags,
        )
    message = cli(home, "scan", "watch")
    found = re.search(
        r"Source: (HTML|RSS) [|] Found: ([1-9][0-9]*) [|] New: ([0-9]+)", message
    )
    require(bool(found), "Unexpected CLI result: " + message[:180])
    require(multiple or int(found[2]) == 1, "Expected a single offer")
    fresh = int(found[3])
    require(fresh <= int(found[2]), "Invalid new article count")
    unread = cli(home, "articles")
    links = re.findall(r"URL: (\S+)", unread)
    root = canonical or base
    require(
        len(links) == fresh and all(s.startswith(root) for s in links), "Wrong inbox"
    )
    if fresh:
        cli(home, "read-all", "-y")
    return {
        "source": found[1],
        "new": fresh,
        "seen": links[0][len(root) :] if fresh else None,
        **(
            {"count": int(found[2]), "links": [s[len(root) :] for s in links]}
            if multiple
            else {}
        ),
    }


def follow(folder):
    from pao.demo import offer

    from .buyer import now
    from .reader import SKU, price_of

    active = dict(sessions(folder))
    checks = dict.fromkeys(KEYS, 0)
    emit({"ready": True})
    for version, line in enumerate(sys.stdin, 2):
        observations = json.loads(line)
        if observations == "revoke":
            for user, sid in active.values():
                user.revoke(sid)
            active.clear()
            emit({"active": 0})
            continue
        require(sorted(observations) == list(KEYS), "Incomplete scan")
        wanted = [
            k for k in KEYS if k in active and observations[k] == 1 and checks[k] < 2
        ]
        start = now()
        emit(wanted)
        quotes = json.loads(input())
        require(sorted(quotes) == wanted, "Wrong quote count")
        results = {}
        for key in wanted:
            checks[key] += 1
            amount = price_of(quotes[key])
            if not amount or now() >= start + 3:
                continue
            user, sid = active[key]
            current = offer(version, total=amount, sku=SKU, until=start + 3)
            if user.decide(sid, current, version, str(version)) == "recorded":
                (receipt,) = user.receipts()
                results[key] = {k: receipt[k] for k in ("total", "sku", "received")}
                del active[key]
        emit(results)


if __name__ == "__main__":
    follow(Path(sys.argv[1]))
