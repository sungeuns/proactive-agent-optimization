"""Isolated guest sessions, actual Store API requests and fresh CLI processes."""

import json
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_pocket_woo as woo

from . import catch_renew_landed_store as shop
from . import catch_renew_pocket_cases as cases

b, need, now = shop.b, shop.need, shop.now
f = cases.f


def run(probe):
    b.bootstrap()
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        shop.setup(temp)
        stack.enter_context(patch.object(b.lab.lab.trial.rt, "HERE", temp))
        ask, ids, port, secret, log = stack.enter_context(b.lab.native.store(False))
        end = (now() // 1000 + 1000) * 1000
        initial = ask("bell", op="reset", until=end // 1000, mask=0)
        result = {
            "end": end,
            "versions": ask("versions"),
            "seed": ask("headroom", op="seed"),
            "initial": initial,
            "cases": [],
        }
        v = b.wire.Verifier(ids, port, secret)
        source = temp / "sample.csv"
        seen = set()

        def call(route, headers, data=None):
            doc, status = v.call(route, headers, data)
            if route == "cart":
                need(headers["Cart-Token"] not in seen)
                seen.add(headers["Cart-Token"])
            return doc, status

        for j in [1, 5] if probe else range(16):
            print("trial", j, flush=True)
            trial = {"j": j, "phases": [], "buyers": []}
            buyers = trial["buyers"]
            for g in range(2):
                buyers.append({"g": g, "rows": [], "actions": []})

            def action(g, verb, ix=None, j=j, buyers=buyers):
                args = [
                    sys.executable,
                    "-B",
                    "-S",
                    "-m",
                    "tools.offerwatch_renew_pocket",
                    verb,
                    str(temp / f"{j}-{g}.db"),
                ]
                user = buyers[g]
                if ix:
                    source.write_text(cases.feed(f.address(g), user["rows"], ix))
                    args.append(str(source))
                    if verb == "start":
                        args.extend([str(f.CAP), "--consent"])
                t = now()
                r = subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=6)
                value = json.loads(r.stdout)
                user["actions"].append(
                    [
                        verb,
                        ix,
                        t,
                        now(),
                        {k: x for k, x in value.items() if k != "ticket"},
                    ]
                )
                return value

            for i, terms in enumerate(cases.scenario(j)):
                step = ask("headroom", op="landed", terms=terms)
                trial["phases"].append(step)
                for g in range(2):
                    v.trace = []
                    t = now()
                    amounts = woo.guest(call, f.address(g), ids[f.KEY])
                    buyers[g]["rows"].append([now(), *amounts, end, t, v.trace])
                if i == 0:
                    for g in range(2):
                        action(g, "start", [0])
                if i == 3:
                    pending = []
                    for g in range(2):
                        r = action(g, "sync", [0, 1 + j % 2, 3])
                        if r["status"] == "incomplete":
                            r = action(g, "sync", [2 - j % 2, 3])
                        pending.append(r)
                        if j % 8 == 6:
                            action(g, "revoke")
            for g, r in enumerate(pending):
                usr = buyers[g]
                if r["status"] == "ask" and j % 8 != 6:
                    v.trace = []
                    t = now()
                    amounts, answer = woo.verify(
                        temp / f"{j}-{g}.db", r, call, f.address(g), ids[f.KEY]
                    )
                    usr["check"] = [t, now(), amounts, answer, v.trace]
                for verb in ("read", "take", "take"):
                    action(g, verb)
                if j % 8 != 6:
                    action(g, "sync", [0, 1, 2, 3])
                    action(g, "read")
            result["cases"].append(trial)
            (b.OUT / f"{j}.json").write_bytes(b.wire.encode(trial))
        result.update(
            after=ask("orders")["count"],
            count=len(log.read_text().splitlines()),
            sessions=len(seen),
        )
        need(result["count"] == 3 * len(seen))
        (b.OUT / "trial.json").write_bytes(b.wire.encode(result))
        print("OK", len(seen), flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
