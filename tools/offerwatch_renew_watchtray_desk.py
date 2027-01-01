"""Optional five-minute loopback window for one local demo basket. No outbound client."""

import secrets
import sys
import tempfile
import time
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import offerwatch_renew_watchtray as tray
from .offerwatch_renew_dailywatch import fields, require
from .offerwatch_renew_offercheck import encode

WIRE = tray.base.wire
STEPS = (289000, 279400, 271720, 289000, 279400, 289000)
KEY = ["Lab1", "Lab", "A", "B"]


def validate(s):
    if s:
        w = s["watch"]
        require(
            w["key"] == KEY and w["cap"] == 280000 and w["row"]["channel"] == "Demo"
        )


def read(path):
    with closing(tray.connect(path)) as db:
        state = tray.load(db)
        validate(state)
        return state


def review(path, ticket, clock=tray.stamp):
    """Only return a current permission, never reconstruct a delayed price."""
    state = read(path)
    if not state:
        return {"status": "retired"}
    w = state["watch"]
    fields(ticket, "entry rev until")
    if w["pending"] != ticket:
        return {"status": "hold"}
    if state["dismissed"] == ticket["entry"]:
        return {"status": "hidden"}
    if not w["now"] <= clock() < ticket["until"]:
        return {"status": "expired"}
    return {"status": "card"}


def fixture(row, now):
    total = row["amount"]
    day = datetime.fromtimestamp(now // 1000, timezone.utc).date().isoformat()
    q = {
        "series": "Lab1",
        "terms": tray.base.qp.TERMS,
        "at": now,
        "until": now + 60000,
        "rev": row["rev"],
        "quote": {
            "shop": "Lab",
            "skus": ["A", "B"],
            "price_minor": [96000, 97000],
            "lines": [["A", 2, total - 97000], ["B", 1, 97000]],
            "basket_minor": total,
            "day": day,
        },
    }
    return {"article": WIRE.article(row).decode("ascii"), "quote": q}


def page(sample):
    with zipfile.ZipFile(sys.argv[0]) as z:
        text = z.read("watchtray.html").decode()
        js = z.read("desk.js").decode()
    label = (
        "기기 실습 · 가상 가격"
        if sample
        else "기기에서 확인 중 · 비회원 A 두 개, B 한 개"
    )
    button = '<button id="advance" disabled>다음 가격</button>' if sample else ""
    controls = f'<section><strong>{label}</strong><p id="notice" role="status">화면을 준비하고 있습니다.</p>{button} <button id="stop">연결 종료</button></section>'
    text = text.replace("connect-src 'none'", "connect-src 'self'").replace(
        "<footer>", controls + "<footer>"
    )
    text = text.replace(
        '<script id="model">',
        '<script>window.watchTrayAction=()=>{};</script><script id="model">',
    )
    return text.replace("</body>", "<script>" + js + "</script></body>").encode()


class Desk:
    def __init__(self, path, event=None):
        self.path = path
        self.event = event
        self.sample = event is None
        self.end = False
        self.index = 0
        self.history = WIRE.History("Demo")
        if self.sample:
            now = tray.stamp()
            row = self.history.record(now - 1000, STEPS[0])
            tray.apply(
                path, "enroll", {"channel": "Demo", "cap": 280000, **fixture(row, now)}
            )
        else:
            s = read(path)
            require(s)
            fields(event, "article quote")
            require(event["quote"]["quote"]["price_minor"] == [96000, 97000])

    def send(self, op, ticket):
        if op == "stop":
            self.end = True
            return {"view": {"status": "waiting"}}
        if op == "review":
            return {"view": review(self.path, ticket)}
        require(op in ("ready", "dismiss", "retire", "next"))
        if op == "next":
            require(self.sample and self.index < len(STEPS) - 1)
        if op in ("dismiss", "retire"):
            view = tray.apply(self.path, op, ticket if op == "dismiss" else {})
        elif not read(self.path):
            view = {"status": "retired"}
        elif self.sample and not self.index and op == "ready":
            view = {"status": "waiting"}
        else:
            if self.sample:
                if op == "next":
                    at = tray.stamp()
                    if at == self.history.at:
                        time.sleep(0.002)
                        at = tray.stamp()
                    self.history.record(at, STEPS[self.index + 1])
                    self.index += 1
                event = fixture(self.history.head, tray.stamp())
            else:
                event = self.event
            view = tray.apply(self.path, "check", event)
            if view["status"] == "card":
                permit = review(self.path, tray.receipt(view))
                if permit["status"] != "card":
                    view = permit
        note = (
            (
                "등록됨 · 289,000원에서 시작합니다.",
                "첫 할인 · 279,400원",
                "같은 할인 중 추가 인하 · 271,720원",
                "종료 · 다시 289,000원",
                "새 할인 · 다시 279,400원",
                "마지막 할인 종료",
            )[self.index]
            if self.sample
            else "한 번 확인한 가격입니다. 기한 뒤에는 새 카트를 확인하세요."
        )
        if view["status"] == "retired":
            note = "이 관심 등록에 대한 확인을 중단했습니다."
        if view["status"] == "hidden":
            note = "이번 할인은 닫았습니다. 다음 할인은 다시 알려 드립니다."
        return {"view": view, "note": note, "last": self.index == len(STEPS) - 1}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def guard(self):
        return (
            self.headers.get("Host") == self.server.host
            and self.path == self.server.route
        )

    def respond(self, code, kind, body):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.guard():
            return self.respond(404, "text/plain", b"")
        self.respond(200, "text/html; charset=utf-8", self.server.html)

    def do_POST(self):
        if (
            not self.guard()
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.respond(403, "text/plain", b"")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            require(0 < size <= 512)
            event = tray.decode(self.rfile.read(size))
            fields(event, "op ticket")
            result = self.server.session.send(event["op"], event["ticket"])
            self.respond(200, "application/json", encode(result))
        except tray.BAD:
            self.respond(409, "text/plain", b"hold")


def serve(session):
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.3
        server.host = "127.0.0.1:" + str(server.server_port)
        server.route = "/" + secrets.token_urlsafe(24)
        server.session = session
        server.html = page(session.sample)
        until = time.monotonic() + 300
        print("http://" + server.host + server.route, flush=True)
        while not session.end and time.monotonic() < until:
            server.handle_request()


def main():
    try:
        if sys.argv[1:] == ["try"]:
            with tempfile.TemporaryDirectory() as tmp:
                serve(Desk(Path(tmp) / "local.db"))
        else:
            op, path = sys.argv[1:]
            require(op == "show")
            serve(Desk(path, tray.decode(sys.stdin.buffer.read(65537))))
        return 0
    except KeyboardInterrupt:
        return 0
    except tray.BAD:
        print("hold", file=sys.stderr)
        return 2
