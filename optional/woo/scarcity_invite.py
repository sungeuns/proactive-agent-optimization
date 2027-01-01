"""One local stock unit, one local decision, three concurrent guest carts."""

import argparse
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools.scarcity import step

from . import scarcity as lab

PATH = lab.REPORT.with_name("scarcity-invite.json")
POSITIONS = (1, 3, 8, 9, 31)
MODES = ("three", "sweep", "short")


def attempt(ask, pool, sessions, place, mode, db):
    start = lab.ms()

    def act(action, **kw):
        event = {
            "op": action,
            "sale": "LAST-LAMP-1",
            "rev": 1,
            "at": (lab.ms() - start) // 1000,
            **kw,
        }
        return step(db, event)

    args = (
        {"parallel": 3} if mode == "three" else {"plan": [100, 50, 3, mode == "sweep"]}
    )
    info = act("publish", limit=1, end=5, **args)
    sizes = info.get("sizes", [3] * 33 + [1])
    n = 0
    winner = None
    waves = []
    for turn, size in enumerate(sizes, 1):
        if winner or lab.ms() - start >= 5000:
            break
        candidates = {}
        if mode == "three":
            candidates["ready"] = [[i, 1] for i in range(n + 1, n + size + 1)]
        tickets = act("offer", turn=turn, **candidates)["checks"]
        assert len(tickets) == size
        wave = {"allocated": size, "chunks": []}
        waves.append(wave)
        for a in range(0, size, 3):
            if winner or lab.ms() - start >= 5000:
                break
            group = tickets[a : a + 3]
            bundle, _ = lab.batch(ask, pool, start, [None] * len(group), sessions)
            wave["chunks"].append(bundle)
            n += len(group)
            if bundle["done"] >= 5000:
                break
            for (operator, ticket), result in zip(group, bundle["rows"], strict=True):
                seen = result["seen"]
                ok = seen["valid"] and int(seen["total"]) <= (
                    100000 if operator >= place else 99999
                )
                if lab.ms() - start >= 5000:
                    break
                answer = act("finish", operator=operator, ticket=ticket, ok=ok)
                assert answer["accepted"]
                if answer["issue"]:
                    assert not winner
                    winner = [operator, lab.ms() - start]
        if winner and len(wave["chunks"]) * 3 < size:
            # Cancel unused tickets, without creating more carts.
            for operator, ticket in tickets[len(wave["chunks"]) * 3 :]:
                if lab.ms() - start >= 5000:
                    break
                assert act("finish", operator=operator, ticket=ticket, ok=False)[
                    "accepted"
                ]
    return {
        "first": place,
        "mode": mode,
        "waves": waves,
        "winner": winner,
        "status": act("status"),
    }


def measure():
    sessions = set()
    with (
        tempfile.TemporaryDirectory() as d,
        lab.shop() as ask,
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        data = {
            "versions": ask("versions"),
            "before": ask("scarcity", op="inventory"),
            "attempts": [],
        }
        for j, place in enumerate(POSITIONS):
            for mode in MODES[j % 3 :] + MODES[: j % 3]:
                result = attempt(
                    ask, pool, sessions, place, mode, Path(d) / f"{place}-{mode}.sqlite"
                )
                data["attempts"].append(result)
                print(place, mode, result["winner"], len(sessions), flush=True)
        data["opened"] = len(sessions)
        data["after"] = ask("scarcity", op="inventory")
        return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true", required=True)
    p.parse_args()
    data = measure()
    PATH.write_text(json.dumps(data, separators=(",", ":")) + "\n")
