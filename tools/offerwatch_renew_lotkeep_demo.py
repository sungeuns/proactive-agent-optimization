"""Use one persistent private inbox. No external delivery or purchase."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

APP = Path(__file__).resolve().with_name("LotKeep.pyz")
if not __package__:
    sys.path.insert(0, str(APP))

from tools import offerwatch_renew_lotkeep as keep
from tools import offerwatch_renew_lotkeep_mcp as pipe

check = keep.check


def call(app, op, db, *args, data=None):
    cmd = [sys.executable, "-I", "-B", "-S", str(app), op, str(db), *args]
    result = subprocess.run(
        cmd,
        input=keep.encode(data) if data is not None else b"",
        capture_output=True,
        env={},
        timeout=10,
        check=True,
    )
    return json.loads(result.stdout)


def read_file(path):
    with open(path, "rb") as f:
        return keep.sync.lot.base.parse(f.read(65537))


def device(app, seller, reader, scope, *, at=None):
    with pipe.server(app, Path(seller).absolute(), scope) as conn:
        packet = conn.read(scope)
    stamp = at if at is not None else time.time_ns() // 1000000
    return call(
        app, "reader", reader, data={"now": stamp, "packet": packet, "cancel": []}
    )


def demo(app, profile, rows):
    scope = keep.identity("shop", ["OW-Q", "OW-S"], "local1")
    with tempfile.TemporaryDirectory() as tmp:
        seller = Path(tmp) / "seller.db"
        reader = Path(tmp) / "watch.db"
        call(app, "new-seller", seller, "shop", "OW-Q", "OW-S", "local1")
        call(app, "new-reader", reader, "local1", "0", data=profile)
        log = []
        for i, row in enumerate(rows):
            packet = call(app, "seller", seller, data=row)
            at = row["observed"]
            current = packet["current"]
            log.append(
                {
                    "seq": current["seq"],
                    "allowed": current["menu"]["allowed"],
                    "lastShort": packet["lastShort"],
                }
            )
            if i == 1:
                log[-1]["offline"] = True
                continue
            out = device(app, seller, reader, scope, at=at)
            log[-1]["reader"] = out
            if i == 2:
                retry = device(app, seller, reader, scope, at=at + 1)
                check(not retry["changed"] and out["inbox"] == retry["inbox"])
                log[-1]["replayed"] = retry
        return log


def main(args):
    if args == ["demo"]:
        folder = APP.parent
        data = read_file(folder / "sample.json")
        return demo(APP, data["profile"], data["rows"])
    if args[:1] == ["read"]:
        _, seller, reader, shop, q, s, series = args
        return device(APP, seller, reader, keep.identity(shop, [q, s], series))
    if args[:1] == ["emit"]:
        _, seller, source = args
        local = read_file(source)
        return call(
            APP,
            "seller",
            seller,
            data={"observed": time.time_ns() // 1000000, "local": local},
        )
    raise ValueError()


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), ensure_ascii=False, indent=2))
    except (*pipe.ERRORS, subprocess.SubprocessError):
        sys.exit("hold")
