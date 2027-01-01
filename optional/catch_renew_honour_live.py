"""Run only with the no-network namespace in catch_renew_honour_run.sh."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_renew_honour as lab
from . import catch_renew_honour_woo_live as store
from .catch_renew_finishline_live import (
    APP,
    HERE,
    OUT,
    agent,
    need,
    now,
    receive,
    write,
)

JS = HERE / "catch_renew_honour_browser.cjs"


def episode(ask, browser, home, reg, name, rep):
    def op(action, **kw):
        return ask("honour", op=action, **kw)

    def cart(route):
        return op("cart", arm=route, sku="OA", zone="04524", qty=1)

    trial = {"reg": reg, "name": name, "history": [], "setup": []}
    for i, price in enumerate([97000 if reg == "new" else 96000, 97000, 96000]):
        trial["setup"].append(op("set", **(lab.prices("stable") | {"price": price})))
        if i == 2:
            trial["terms"] = op("issue", seconds=5)
        trial["history"].append(cart("base"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        trial["initial"] = cart("cap")
        anchor, fresh, past = lab.inputs(trial)
        db, raw, private = [home / n for n in ("watch.db", "public.csv", "limits.csv")]
        private.write_text("sku,budget_krw\nOA,100000\n")
        raw.write_text(anchor)
        agent("enroll", db, raw, private, "--consent")

        def check(index):
            target = home / f"private{index}.db"
            path = home / f"price{index}.csv"
            shutil.copyfile(db, target)
            path.write_text((fresh, past)[index])
            return agent("inspect", target, path)

        docs, approval = lab.documents(trial)
        step = (lab.REG.index(reg) * 7 + lab.SCENES.index(name) + 4 * rep) % 8
        order = list(range(8))
        trial["order"] = order[step:] + order[:step]
        write(
            browser,
            {
                "op": "run",
                "docs": docs,
                "approval": approval,
                "withdraw": name == "revoke",
                "order": trial["order"],
            },
        )
        while True:
            m = receive(browser)
            kind = m["op"]
            if kind == "done":
                trial["page"] = m["result"]
                trial["wire"] = m["log"]
                break
            data = m["data"]
            if kind == "inspect":
                need(data["raw"] == [fresh] * 2 + [past] * 6)
                trial["inspect"] = now()
                a, b = trial["checks"] = list(pool.map(check, [0, 1]))
                result = [a] * 2 + [b] * 6
                trial["ready"] = now()
            elif kind == "change":
                trial["changing"] = now()
                if name == "revoke":
                    for i in range(2):
                        need(
                            agent("revoke", home / f"private{i}.db", "OA")
                            == {"status": "revoked"}
                        )
                trial["change"] = op("set", **lab.prices(name))
                result = True
            elif kind == "check":
                trial["last"] = cart("cap")
                result = lab.receipt(trial["last"])
            elif kind == "act":
                trial["requested"] = data["requested"]
                routes = lab.ROUTE[:: -1 if rep else 1]
                trial["actual"] = dict(zip(routes, pool.map(cart, routes), strict=True))
                result = {r: lab.receipt(c) for r, c in trial["actual"].items()}
            else:
                raise ValueError(m)
            write(browser, {"handle": m["handle"], "response": result})
    return trial


def measure(browser, rep, smoke):
    with store.environment() as ask:
        run = {
            "versions": ask("versions"),
            "ids": ask("honour", op="setup"),
            "trials": [],
        }
        cases = [(r, n) for r in lab.REG for n in lab.SCENES]
        for reg, name in (
            [("back", "one"), ("new", "stock")] if smoke else cases[:: -1 if rep else 1]
        ):
            with tempfile.TemporaryDirectory() as tmp:
                t = episode(ask, browser, Path(tmp), reg, name, rep)
                run["trials"].append(t)
                p = t["page"]
                print(
                    rep,
                    reg,
                    name,
                    t["ready"] - p["start"],
                    p["act"],
                    p["requested"],
                    sum(p["decisions"]),
                    flush=True,
                )
        run["end"] = ask("honour", op="close")
        return run


def main():
    need(
        str(HERE) == "/lab/optional"
        and not list(OUT.iterdir())
        and sys.argv[1:] in (["--measure"], ["--smoke"])
    )
    os.umask(0o077)
    smoke = sys.argv[1:] == ["--smoke"]
    files = [
        APP,
        JS,
        HERE / "catch_renew_honour_live.py",
        HERE.parent / "tools/offerwatch_renew_honour.js",
        HERE.parent / "tools/offerwatch_renew_crossing.js",
        store.PHP,
        Path(store.__file__),
    ]
    doc = {"hashes": {p.name: lab.sha(p.read_bytes()) for p in files}, "runs": []}
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                tmp + "/key",
                "-out",
                tmp + "/cert",
            ],
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=20,
        )
        with subprocess.Popen(
            ["node", JS, tmp], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        ) as browser:
            try:
                msg = receive(browser)
                need(msg["op"] == "ready")
                doc["browser"] = msg["version"]
                print(msg, flush=True)
                for rep in range(1 if smoke else 2):
                    doc["runs"].append(measure(browser, rep, smoke))
                    (OUT / f"through-{rep}.json").write_text(
                        json.dumps(doc, separators=(",", ":")) + "\n"
                    )
            finally:
                if browser.poll() is None:
                    write(browser, {"op": "stop"})
                    browser.stdin.close()
            need(browser.wait(timeout=10) == 0)


if __name__ == "__main__":
    main()
