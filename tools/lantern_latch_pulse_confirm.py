"""One live, single-owner approval for every saved-watch lookup over MCP."""

import argparse
import json
import os
import secrets
import select
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import lantern_latch_pulse_assistant as a

p = a.p
WAIT = 30
DENIAL = "Check not authorized or unavailable"
INFO = {"name": "offerwatch-local", "version": "0.2.0"}
COPY = {
    "ko": (
        "예시 매장",
        "내 기기의 기존 가격 알림",
        "현재 검산할 할인이 있는지 한 번 조회하고 상태를 이 비서에 공유할까요? 상품과 예산은 보내지 않습니다. 새 알림도 보내지 않습니다.",
        "이번 한 번만 조회 허용",
    ),
    "en": (
        "Sample shop",
        "Saved alerts on this device",
        "Check once for a discount awaiting verification and share the status with this assistant? Items and limits stay local. No alert will be sent.",
        "Allow this check once",
    ),
    "ja": (
        "サンプル店舗",
        "この端末に保存した価格アラート",
        "確認が必要な値下げを一度調べ、状態をこのアシスタントに共有しますか？商品と予算は送信せず、新たな通知も行いません。",
        "今回だけ確認を許可",
    ),
}


def form(lang, sample):
    example, private, msg, title = COPY[lang]
    return {
        "mode": "form",
        "message": (example if sample else private) + " · " + msg,
        "requestedSchema": {
            "type": "object",
            "properties": {"review": {"type": "boolean", "title": title}},
            "required": ["review"],
        },
    }


def packet(key, result, modern):
    if modern:
        result = {"resultType": "complete", **result}
    return {"jsonrpc": "2.0", "id": key, "result": result}


def denied(key, modern):
    return packet(
        key, {"isError": True, "content": [{"type": "text", "text": DENIAL}]}, modern
    )


def supports(caps):
    if type(caps) is not dict:
        return False
    elicitation = caps.get("elicitation")
    return type(elicitation) is dict and (
        not elicitation or type(elicitation.get("form")) is dict
    )


@dataclass(frozen=True)
class Pending:
    key: int | str
    challenge: str
    binding: bytes | None
    until: float


class NoData:
    """The common parser may validate a call. It never holds the actual reader."""

    @staticmethod
    def check():
        return {}


class Gate:
    def __init__(self, reader, lang, *, clock=time.monotonic, sample=False):
        self.parser = a.Session(NoData(), lang)
        self.reader = reader
        self.lang = lang
        self.clock = clock
        self.sample = sample
        self.legacy = False
        self.modern = False
        self.pending = None

    def _clear(self, *, cancelled=False):
        item, self.pending = self.pending, None
        if item is None or item.binding is not None:
            return []
        notice = {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": item.challenge},
        }
        return [notice] if cancelled else [notice, denied(item.key, False)]

    def expire(self):
        if self.pending and self.clock() >= self.pending.until:
            return self._clear()
        return []

    def _finish(self, item, key, answer):
        modern = item.binding is not None
        if (
            type(answer) is not dict
            or set(answer) != {"action", "content"}
            or answer["action"] != "accept"
            or type(answer["content"]) is not dict
            or set(answer["content"]) != {"review"}
            or answer["content"]["review"] is not True
            or self.clock() >= item.until
        ):
            return denied(key, modern)
        try:
            data = self.reader.check()
            status = data["status"]
            if status in ("needs_verification", "no_match", "uncertain") and p.encode(
                data
            ) == p.encode(a.reply(status, self.sample)):
                return packet(
                    key,
                    {
                        "isError": False,
                        "structuredContent": data,
                        "content": [{"type": "text", "text": p.encode(data).decode()}],
                    },
                    modern,
                )
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
            RuntimeError,
        ):
            pass
        return denied(key, modern)

    def handle(self, msg):
        return self.expire() + self._route(msg)

    def _route(self, msg):
        if type(msg) is not dict:
            return [a.fail(None, -32600, "Invalid request")]
        key = msg.get("id")
        method = msg.get("method")
        params = msg.get("params", {})
        item = self.pending
        if "method" not in msg and ("result" in msg or "error" in msg):
            if not item or item.binding is not None or item.challenge != key:
                return []
            self.pending = None
            valid = msg.get("jsonrpc") == "2.0" and set(msg) == {
                "jsonrpc",
                "id",
                "result",
            }
            return [self._finish(item, item.key, msg.get("result") if valid else None)]
        if (
            method == "notifications/cancelled"
            and "id" not in msg
            and msg.get("jsonrpc") == "2.0"
            and type(params) is dict
            and item
            and type(params.get("requestId")) is type(item.key)
            and params["requestId"] == item.key
        ):
            return self._clear(cancelled=True)

        meta = params.get("_meta", {}) if type(params) is dict else {}
        modern = type(meta) is dict and a.KEY + "protocolVersion" in meta
        retry = (
            method == "tools/call"
            and type(params) is dict
            and bool(params.keys() & {"requestState", "inputResponses"})
        )
        if self.modern and not modern and method == "initialize":
            if "id" not in msg:
                return []
            return [
                a.fail(
                    key if type(key) in (str, int) else None, -32602, "Invalid params"
                )
            ]
        parsed = msg
        if retry:
            # A reply to this form consumes it, including an incomplete answer.
            # An unrelated stale reply must not dismiss a newer form.
            if (
                item
                and item.binding is not None
                and params.get("requestState") == item.challenge
            ):
                self.pending = None
            parsed = msg | {
                "params": {
                    k: v
                    for k, v in params.items()
                    if k not in ("requestState", "inputResponses")
                }
            }
        response = self.parser.handle(parsed)
        if response is None:
            return []
        if "error" in response:
            return [response]
        result = response["result"]
        if (modern and self.parser.phase != "new") or (not modern and self.modern):
            return [a.fail(key, -32602, "Invalid params")]
        if modern:
            self.modern = True
        if method == "initialize":
            self.legacy = supports(params["capabilities"])
            result["serverInfo"] = INFO
        if method == "server/discover":
            result["_meta"][a.KEY + "serverInfo"] = INFO
        if method != "tools/call" or result.get("isError") is not False:
            return [response]

        binding = None
        if modern:
            caps = meta[a.KEY + "clientCapabilities"]
            if not supports(caps):
                return [denied(key, True)]
            try:
                binding = p.encode([meta.get(a.KEY + "clientInfo"), caps])
            except (ValueError, TypeError, RecursionError):
                return [denied(key, True)]
        elif not self.legacy:
            return [denied(key, False)]
        if retry:
            answers = params.get("inputResponses")
            if (
                not modern
                or not item
                or item.binding != binding
                or item.key == key
                or params.get("requestState") != item.challenge
                or type(answers) is not dict
                or set(answers) != {"confirm"}
            ):
                return [denied(key, modern)]
            return [self._finish(item, key, answers["confirm"])]
        if item:
            if item.key == key:
                return (
                    self._clear() if not modern else [*self._clear(), denied(key, True)]
                )
            return [denied(key, modern)]
        token = secrets.token_hex(24)
        self.pending = Pending(key, token, binding, self.clock() + WAIT)
        request = {
            "method": "elicitation/create",
            "params": form(self.lang, self.sample),
        }
        if modern:
            return [
                packet(
                    key,
                    {
                        "resultType": "input_required",
                        "requestState": token,
                        "inputRequests": {"confirm": request},
                    },
                    True,
                )
            ]
        return [{"jsonrpc": "2.0", "id": token, **request}]


def serve(gate, stream, out):
    def send(replies):
        for response in replies:
            out.write(p.encode(response) + b"\n")
            out.flush()

    fd = stream.fileno()
    buffer = bytearray()
    while True:
        send(gate.expire())
        delay = (
            None if gate.pending is None else max(0, gate.pending.until - gate.clock())
        )
        if not select.select([fd], [], [], delay)[0]:
            continue
        part = os.read(fd, 8192)
        if not part:
            gate.pending = None
            return
        buffer.extend(part)
        while b"\n" in buffer:
            at = buffer.index(b"\n") + 1
            if at > a.LIMIT:
                send([a.fail(None, -32700, "Parse error")])
                return
            raw = buffer[:at]
            del buffer[:at]
            try:
                request = json.loads(
                    raw.decode("utf-8"),
                    object_pairs_hook=p.f.unique,
                    parse_constant=a.invalid_number,
                )
            except (ValueError, RecursionError):
                send([*gate._clear(), a.fail(None, -32700, "Parse error")])
            else:
                send(gate.handle(request))
        if len(buffer) >= a.LIMIT:
            send([a.fail(None, -32700, "Parse error")])
            return


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("mode", choices=("demo", "config", "serve", "check"))
    cli.add_argument("--lang", choices=tuple(COPY), default="ko")
    cli.add_argument("--sample", action="store_true")
    for key in ("source", "device", "series"):
        cli.add_argument("--" + key)
    args = cli.parse_args()
    files = args.source, args.device, args.series
    sample = args.sample or args.mode == "demo"
    if (sample and any(v is not None for v in files)) or (
        not sample and not all(files)
    ):
        cli.error("Select --sample or supply --source, --device and --series together")
    if args.mode == "config":
        if not sample:
            cli.error("Only sample settings can be exported")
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
        reader = a.Sample() if sample else a.Reader(*files)
        if args.mode == "serve":
            serve(
                Gate(reader, args.lang, sample=sample),
                sys.stdin.buffer,
                sys.stdout.buffer,
            )
        else:
            print(p.encode(reader.check()).decode())
    except (ValueError, OSError, sqlite3.Error):
        raise SystemExit("Local watch unavailable") from None
