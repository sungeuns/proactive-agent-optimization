"""Offline kit. No implicit enrollment, setup, login or message delivery."""

import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_field_cases as cases
from tools import offerwatch_catch_field_probe as probe
from tools import offerwatch_catch_field_watch as watch

api, agent, sync, need = watch.api, watch.agent, watch.sync, watch.need


def demo():
    """Use catalog subscription signals and a real device clock with local fake quotes."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        shop, device = root / "offers.db", root / "user.db"
        t = watch.clock() // 1000 - 2
        boards = [api.example(i) for i in range(3)]
        for i, b in enumerate(boards):
            b["at"] = t + i
            for row in b["offers"]:
                row.update(start=t - 60, end=t + 120)
        boards[0]["offers"][0]["price"] = 120000
        boards[1]["offers"][0]["episode"] = "A1"
        boards[1]["offers"][1]["episode"] = "B2"
        boards[2]["offers"][0]["episode"] = "A1"
        boards[2]["offers"].pop(1)
        sync.publish(shop, boards[0])
        api.transfer(shop, device, first=True)
        watch.follow(device, "P001", 100000, watch.clock())
        sync.device(
            device, "arm", {"sku": "P002", "limit": 100000, "now": watch.clock()}
        )
        with watch.session(shop) as reader:
            start = reader.consume(device, True, 5)
            need(start["local"] == {"status": "checked", "requests": []})
            sync.publish(shop, boards[1])
            update = reader.consume(device, timeout=5)
            first, second = update["local"]["requests"]
            need([first["sku"], second["sku"]] == ["P001", "P002"])
            q = {k: boards[1][k] for k in cases.app.SCOPE}
            q.update(
                {
                    k: boards[1]["offers"][0][k]
                    for k in ("sku", "episode", "end", "price", "active")
                }
            )
            q.update(fee=0, stock=True, checked_ms=watch.clock())
            packet = (shop, device, first["sku"], first["ticket"], q)
            result = watch.confirm(*packet)
            need(result["status"] == "local_card")
            repeat = watch.confirm(*packet)
            sync.publish(shop, boards[2])
            pending = (shop, device, second["sku"], second["ticket"], {})
            before = watch.confirm(*pending)
            need(before["status"] == "refresh")
            removed = reader.consume(device, timeout=5)
            need(removed["local"] == {"status": "checked", "requests": []})
            superseded = watch.confirm(*pending)
        return {
            "events": [start["kind"], update["kind"], removed["kind"]],
            "checks": [first["sku"], second["sku"]],
            "first_drop": result["status"],
            "repeat": repeat["status"],
            "before_sync": before["status"],
            "removed": superseded["status"],
            "orders": 0,
            "messages": 0,
        }


def command(args):
    if args in ([], ["demo"]):
        return demo()
    if args[0] == "budget" and len(args) == 4:
        n, budget = int(args[1]), int(args[2])
        return {k: probe.simulate(n, budget, args[3], k) for k in probe.STRATEGIES}
    if args[0] == "compare" and len(args) in (2, 3):
        budget = int(args[2]) if len(args) == 3 else None
        return {k: cases.simulate(args[1], k, budget=budget) for k in cases.MODES}
    if args[0] == "catalog" and len(args) == 2:
        return cases.fixture(args[1])[1]
    if args[0] == "render" and len(args) == 3:
        return cases.app.render(api.read_file(args[2]), args[1])
    if args[0] == "publish-profile" and len(args) == 4:
        need(args[2] in ("jsonld_id", "html_id"))
        with Path(args[3]).open("rb") as stream:
            raw = stream.read(agent.LIMIT + 1)
        return {"token": sync.publish(args[1], cases.app.parse(raw, args[2]))}
    if args[0] == "follow" and len(args) == 4:
        return watch.follow(args[1], args[2], int(args[3]), watch.clock())
    if args[0] == "confirm":
        need(len(args) == 6)
        return watch.confirm(
            args[1], args[2], args[3], int(args[4]), api.read_file(args[5])
        )
    return api.command(args)


def main():
    try:
        args = sys.argv[1:]
        if len(args) == 2 and args[0] == "mcp":
            api.server.main(args[1])
            return
        if len(args) == 3 and args[0] == "listen":
            watch.listen(args[1], args[2])
            return
        out = command(args)
        if type(out) is bytes:
            sys.stdout.buffer.write(out)
        else:
            sys.stdout.buffer.write(agent.encode(out) + b"\n")
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (*sync.ERRORS, sqlite3.Error, OSError, subprocess.SubprocessError):
        print(
            "보류했습니다. 명령과 입력 파일, 시각, 연결을 확인하세요.", file=sys.stderr
        )
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
