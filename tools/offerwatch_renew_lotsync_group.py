"""Reuse a public LotSync reading across consented watches within one private agent."""

import json
import sys
import tempfile
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().with_name("LotSync.pyz")))

from tools import offerwatch_renew_lotsync as sync
from tools import offerwatch_renew_lotsync_client as client

check = sync.check


class Group:
    """No shared shopper state. One group per trusted store, variant pair and market."""

    def __init__(self, data):
        sync.fields(data, {"shop", "skus", "watches"})
        rows = data["watches"]
        check(type(rows) is list and 1 <= len(rows) <= 256)
        self.watches = {}
        for row in rows:
            sync.fields(row, {"id", "repeat", "a", "b", "fee", "cap"})
            name = row["id"]
            check(type(name) is str and sync.lot.base.SKU.fullmatch(name))
            check(name not in self.watches and row["repeat"] is True)
            self.watches[name] = sync.Watch(
                data["shop"], data["skus"], row["a"], row["b"], row["fee"], row["cap"]
            )
        self.at = -1

    def apply(self, now, frame=None, *, cancel=()):
        sync.number(now, 0, sync.LIMIT)
        check(
            now >= self.at
            and type(cancel) in (list, tuple)
            and all(type(x) is str for x in cancel)
        )
        revoked = set(cancel)
        check(len(revoked) == len(cancel) and revoked <= self.watches.keys())
        first = next(iter(self.watches.values()))
        if frame is not None:
            sync.validate(frame, first.shop, first.skus)
            check(frame["observed"] <= now)
        out = {}
        for name, w in self.watches.items():
            row = (
                w.step(now, None, cancel=True)
                if name in revoked
                else w.step(now, frame)
            )
            if row["action"] != "hold":
                out[name] = [row["action"], row["total"]]
        self.at = now
        return {
            "at": now,
            "actions": out,
            "visible": sum(w.visible for w in self.watches.values()),
        }


def demo(app, source, config):
    check(config["shop"] == "shop" and config["skus"] == client.SKUS)
    engine = Group(config)
    pub = sync.Publisher("shop", client.SKUS)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp).resolve() / "board.json"
        frames = []
        for _ in range(6):
            row = sync.lot.base.parse(source.readline(65537))
            sync.fields(row, {"observed", "local"})
            frames.append(pub.publish(**row)[0])
        check(not source.read(1))
        client.replace(path, frames[0])
        stats = []
        with client.server(app, path, False) as server:
            for frame in frames:
                client.replace(path, frame)
                row = engine.apply(frame["observed"], server.read())
                stats.append([row["at"], len(row["actions"]), row["visible"]])
            return {
                "watches": len(engine.watches),
                "reads": server.count,
                "observations": stats,
            }


def main():
    op, path, *args = sys.argv[1:]
    with open(path, "rb") as cfg:
        config = sync.lot.base.parse(cfg.read(65537))
    if op == "demo" and len(args) == 1:
        app = Path(__file__).resolve().with_name("LotSync.pyz")
        with open(args[0], "rb") as source:
            print(json.dumps(demo(app, source, config)))
    else:
        check(op == "follow" and not args)
        engine = Group(config)
        while raw := sys.stdin.buffer.readline(65537):
            row = sync.lot.base.parse(raw)
            sync.fields(row, {"now", "frame", "cancel"})
            print(json.dumps(engine.apply(**row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        TypeError,
        OSError,
        OverflowError,
        IndexError,
        KeyError,
        RecursionError,
    ):
        sys.exit("hold")
