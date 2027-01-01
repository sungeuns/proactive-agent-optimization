"""One read-only MCP tool per private continuous watch. No delivery authority."""

import argparse
import json
import re
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_continuous as live
from . import lantern_latch_pulse_relay as relay

need = p.need
TITLE = "check_saved_price_alerts"
DETAIL = {
    "en": "Check existing price alerts now. Review missed discounts for saved watches using their current limits. Read only. No setup, changes, cancellations or live price search.",
    "ko": "이미 등록한 가격 알림을 지금 확인합니다. 저장한 조건 그대로 놓친 할인이 있는지 확인할 때만 사용합니다. 새 등록, 변경, 취소, 현재가 검색은 지원하지 않습니다.",
    "ja": "登録済みの価格アラートを今確認します。保存した条件で見逃した値下げがあるか調べる場合のみ使います。新規登録、変更、解除、現在価格の検索には使えません。",
}

LEGACY, MODERN = "2025-11-25", "2026-07-28"
KEY = "io.modelcontextprotocol/"
INFO = {"name": "offerwatch-local", "version": "0.1.0"}
CAPS = {"tools": {}, "prompts": {}}
SHORTCUT = "review_saved_alerts"
LABEL = {
    "ko": "등록한 가격 알림 확인",
    "en": "Review saved price alerts",
    "ja": "登録済みの価格アラートを確認",
}
REQUEST = {
    "ko": "저장한 가격 알림 확인해 줘.",
    "en": "Check my saved price alerts.",
    "ja": "保存した価格アラートを確認して。",
}
LIMIT = 65536


def tool(lang):
    return {
        "name": TITLE,
        "description": DETAIL[lang],
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
            "idempotentHint": True,
        },
    }


def reply(status, sample=False):
    return {"status": status, "may_display": False, "sample": sample}


@contextmanager
def snapshot(path, identity, role):
    """Hold the read transaction until both snapshots have been checked."""
    need(relay._identity(path) == identity)
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        need(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        row = db.execute(
            "SELECT state FROM pulse WHERE role=? AND length(state)<=?", (role, p.LIMIT)
        ).fetchone()
        need(row is not None)
        data = p.parse(row[0])
        need(p.encode(data) == row[0])
        yield data
        need(relay._identity(path) == identity)


def status(watch, state, series):
    live._check(state)
    live.local._fresh(state, series, live.AGE_MS)
    prices = watch["prices"]
    p.totals(prices)
    seq, at, _ = watch["head"]
    need(watch["head"] == p.checkpoint(series, seq, at, prices))
    need(prices.keys() == state["prices"].keys())
    seen = watch["continuous"]["seen"]
    need(type(seen) is int and at <= seen)
    pending, held, caps = watch["pending"], watch["unknown"], watch["caps"]
    need(type(pending) is dict and pending.keys() <= caps.keys())
    need(held == sorted(set(held)) and set(held) <= caps.keys() - pending.keys())
    need(all(prices[k] <= caps[k] for k in held))
    for k, row in pending.items():
        p.f.fields(row, "origin through total")
        p.f.positive(row["origin"])
        p.f.positive(row["total"])
        p.f.positive(row["through"])
        need(1 < row["origin"] <= row["through"] == seq)
        need(row["total"] == prices[k] <= caps[k])
    # Reuse the relay's enrollment and timeline checks. Advance a private
    # in-memory copy only, leaving the real cursor and pending rows untouched.
    relay._candidates(watch, state)
    if seq < state["head"][0]:
        live._advance(watch, state)
    live.local._fresh(state, series, live.AGE_MS)
    now = p.f.now()
    if any((state["terms"][k][2] or 0) > now for k in pending):
        return "needs_verification"
    return "uncertain" if pending or watch["unknown"] else "no_match"


class Reader:
    def __init__(self, source, device, series):
        p.series_id(series)
        self.source, self.device = Path(source).absolute(), Path(device).absolute()
        self.shop, self.slot = map(relay._identity, (self.source, self.device))
        need(self.shop != self.slot)
        self.series = series
        self.registration = None

    def check(self):
        try:
            with snapshot(self.device, self.slot, "agent") as watch:
                need(not watch.get("closed"))
                with snapshot(self.source, self.shop, live.ROLE) as state:
                    registration = p.digest(
                        [
                            watch["continuous"]["uid"],
                            watch["continuous"]["identity"],
                            watch["caps"],
                        ]
                    )
                    need(self.registration in (None, registration))
                    result = reply(status(watch, state, self.series))
                self.registration = registration
                return result
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            RecursionError,
            OSError,
            sqlite3.Error,
            OverflowError,
        ):
            return reply("unavailable")


class Sample:
    """Build an isolated crossing on demand. Never accept a caller's file path."""

    @staticmethod
    def check():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source, device = root / "shop", root / "agent"
            now = p.f.now() // 1000

            def stamp(t):
                return datetime.fromtimestamp(now + t, UTC).isoformat()

            for offset, price in ((-2, 99000), (-1, 102000), (0, 99000)):
                doc = (
                    "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
                    f"TEA,120000 KRW,{price - 4000} KRW,{stamp(-60)}/{stamp(600)},"
                    f"KR:::4000 KRW,in_stock,{stamp(offset)}\n"
                ).encode()
                live.capture(source, "Cafe", doc)
                if offset == -2:
                    live.enroll(device, source, "Cafe", {"TEA": 100000})
            return Reader(source, device, "Cafe").check() | {"sample": True}


def client(info):
    return type(info) is dict and all(
        type(info.get(k)) is str for k in ("name", "version")
    )


def fail(key, code, message, **extra):
    error = {"code": code, "message": message, **extra}
    return {"jsonrpc": "2.0", "id": key, "error": error}


class Session:
    def __init__(self, reader, lang):
        self.reader, self.card, self.phase = reader, tool(lang), "new"
        self.lang = lang

    def handle(self, msg):
        if (
            type(msg) is not dict
            or msg.get("jsonrpc") != "2.0"
            or type(msg.get("method")) is not str
            or set(msg) - {"jsonrpc", "id", "method", "params"}
        ):
            return fail(None, -32600, "Invalid request")
        method, params = msg["method"], msg.get("params", {})
        if "id" not in msg:
            if (
                method == "notifications/initialized"
                and self.phase == "initializing"
                and type(params) is dict
                and not params.keys() - {"_meta"}
            ):
                self.phase = "ready"
            return None
        key = msg["id"]
        if type(key) not in (int, str):
            return fail(None, -32600, "Invalid request")
        invalid = fail(key, -32602, "Invalid params")
        if type(params) is not dict or type(params.get("_meta", {})) is not dict:
            return invalid
        meta = params.get("_meta", {})
        args = {k: v for k, v in params.items() if k != "_meta"}
        modern = KEY + "protocolVersion" in meta
        if modern:
            version = meta[KEY + "protocolVersion"]
            if (
                type(version) is not str
                or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", version)
                or type(meta.get(KEY + "clientCapabilities")) is not dict
                or (KEY + "clientInfo" in meta and not client(meta[KEY + "clientInfo"]))
            ):
                return invalid
            if version != MODERN:
                return fail(
                    key,
                    -32022,
                    "Unsupported protocol version",
                    data={"supported": [MODERN, LEGACY], "requested": version},
                )
        result = {"resultType": "complete"} if modern else {}
        if method == "server/discover":
            if not modern or args:
                return invalid
            result.update(
                supportedVersions=[MODERN],
                capabilities=CAPS,
                _meta={KEY + "serverInfo": INFO},
            )
        elif method == "initialize" and not modern:
            if (
                self.phase != "new"
                or type(args.get("protocolVersion")) is not str
                or type(args.get("capabilities")) is not dict
                or not client(args.get("clientInfo"))
            ):
                return invalid
            self.phase = "initializing"
            result.update(protocolVersion=LEGACY, capabilities=CAPS, serverInfo=INFO)
        elif method == "ping" and not modern:
            if args:
                return invalid
        elif method not in ("tools/list", "tools/call", "prompts/list", "prompts/get"):
            return fail(key, -32601, "Method not found")
        elif not modern and self.phase != "ready":
            return invalid
        elif method in ("tools/list", "prompts/list"):
            if args:
                return invalid
            if method == "tools/list":
                result["tools"] = [self.card]
            else:
                result["prompts"] = [
                    {
                        "name": SHORTCUT,
                        "title": LABEL[self.lang],
                        "description": DETAIL[self.lang],
                        "arguments": [],
                    }
                ]
            if modern:
                result.update(ttlMs=0, cacheScope="private")
        elif method == "prompts/get":
            if args not in ({"name": SHORTCUT}, {"name": SHORTCUT, "arguments": {}}):
                return invalid
            result.update(
                description=LABEL[self.lang],
                messages=[
                    {
                        "role": "user",
                        "content": {"type": "text", "text": REQUEST[self.lang]},
                    }
                ],
            )
        elif (
            args.get("name") != TITLE
            or args.keys() - {"name", "arguments"}
            or type(args.get("arguments", {})) is not dict
        ):
            return invalid
        elif args.get("arguments"):
            result.update(
                isError=True,
                content=[{"type": "text", "text": "No arguments accepted"}],
            )
        else:
            answer = self.reader.check()
            result.update(
                isError=False,
                structuredContent=answer,
                content=[{"type": "text", "text": p.encode(answer).decode("ascii")}],
            )
        return {"jsonrpc": "2.0", "id": key, "result": result}


def invalid_number(_):
    raise ValueError


def serve(session, stream, out):
    for raw in iter(lambda: stream.readline(LIMIT + 1), b""):
        if len(raw) > LIMIT or not raw.endswith(b"\n"):
            out.write(p.encode(fail(None, -32700, "Parse error")) + b"\n")
            out.flush()
            return
        try:
            msg = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=p.f.unique,
                parse_constant=invalid_number,
            )
            result = session.handle(msg)
        except (ValueError, RecursionError):
            result = fail(None, -32700, "Parse error")
        except (OSError, sqlite3.Error, OverflowError):
            result = fail(None, -32603, "Internal error")
        if result is not None:
            out.write(p.encode(result) + b"\n")
            out.flush()


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("mode", choices=("demo", "serve", "config", "check"))
    cli.add_argument("--lang", choices=tuple(DETAIL), default="ko")
    cli.add_argument("--sample", action="store_true")
    for key in ("source", "device", "series"):
        cli.add_argument("--" + key)
    args = cli.parse_args()
    private = (args.source, args.device, args.series)
    sample = args.sample or args.mode == "demo"
    if (sample and any(v is not None for v in private)) or (
        not sample and not all(private)
    ):
        cli.error(
            "Select only --sample or supply --source, --device and --series together"
        )
    if args.mode == "config":
        if not sample:
            cli.error("Only the sample configuration can be exported")
        opts = [
            "-I",
            "-B",
            str(Path(sys.argv[0]).resolve()),
            "serve",
            "--sample",
            "--lang",
            args.lang,
        ]
        print(
            json.dumps(
                {
                    "mcpServers": {
                        "offerwatch": {"command": sys.executable, "args": opts}
                    }
                },
                indent=2,
            )
        )
        return
    try:
        reader = Sample() if sample else Reader(*private)
        if args.mode in ("demo", "check"):
            print(p.encode(reader.check()).decode())
        else:
            serve(Session(reader, args.lang), sys.stdin.buffer, sys.stdout.buffer)
    except (ValueError, OSError, sqlite3.Error):
        raise SystemExit("Local watch unavailable") from None
