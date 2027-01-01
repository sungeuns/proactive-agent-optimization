"""Optional handoff to an assistant. The owner supplies all paths and clocks."""

import json
import sqlite3
import sys

from tools import offerwatch_catch_ring as ring

DESCRIPTIONS = {
    "verify_watch": "기존 관심 상품의 새 가격을 매장에서 한 번 다시 확인한다. 이 감시에서 사용할 수 있는 유일한 재조회 기회가 소모된다.",
    "stay_idle": "새 재조회 조건을 충족하지 않으면 사용한다. 어떤 조치도 하지 않고 기다린다.",
}
READY = "등록 뒤 기기에서 판정한 이벤트입니다. 배송 포함 가격이 한도를 초과했다가 예산 안으로 다시 들어왔습니다. 유효한 감시의 유일한 재조회 기회가 남아 있습니다."


def offer(path, latest, now):
    status = ring.handle(path, ["status", now, latest])
    if status["status"] != "ready":
        return status | {"tools": []}
    return status | {
        "message": READY,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
            }
            for name, description in DESCRIPTIONS.items()
        ],
    }


def decide(path, at_offer, latest, now, proposal):
    # The host supplies one normalized proposal, never a tool-supplied path.
    ring.need(type(proposal) is dict and set(proposal) == {"name", "arguments"})
    ring.need(proposal["arguments"] == {} and proposal["name"] in DESCRIPTIONS)
    ring.positive(at_offer)
    ring.need(at_offer == latest)
    if proposal["name"] == "stay_idle":
        ring.handle(path, ["status", now, latest])
        return ring.view("idle")
    return ring.handle(path, ["claim", now, latest])


def command(args):
    if args[:1] not in (["offer"], ["decide"]):
        return ring.command(args)
    op, path, *clocks = args
    for v in clocks:
        ring.name(v, r"[1-9][0-9]{0,9}")
    if op == "offer":
        latest, now = map(int, clocks)
        return offer(path, latest, now)
    start, latest, now = map(int, clocks)
    raw = sys.stdin.buffer.read(1025)
    ring.need(0 < len(raw) <= 1024)
    return decide(path, start, latest, now, ring.decode(raw))


def run():
    try:
        print(
            json.dumps(
                command(sys.argv[1:]),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        sqlite3.Error,
        RecursionError,
        OverflowError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
