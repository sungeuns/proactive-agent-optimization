"""Check a five-product shared stream against actual disposable WooCommerce carts."""

import argparse
import json
import select
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import meter_cli, meter_probe, rejoin_store

OUT = meter_probe.OUT.with_name("refill-cli.json")
PIN = "ac0d374cb9db4938226625b417bdbba7cf2047598025070fabaca6b1773ef4fb"
CASES = ("once", "retry", "restart")
PRICES = [97000, 96000, 95000, 97000, 98000]
ROWS = [[f"A{i}", str(p), str(p + 3000)] for i, p in enumerate(PRICES)]


def exercise(node, ask, ids, runtime, case):
    root = runtime["root"]
    site = root / "wordpress"
    target = root / case
    cfg = site / "wp-config.php"
    db = target / "merchant.sqlite"
    env = runtime["env"] | {
        "PATH": str(root) + ":" + runtime["env"]["PATH"],
        "LANG": "C.UTF-8",
    }

    def command(op, *args):
        with cfg.open("x") as stream:
            stream.write(meter_probe.CONFIG)
        try:
            p = subprocess.run(
                [node, meter_cli.SCRIPT, op, target, *args],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                timeout=40,
                check=True,
            )
        finally:
            cfg.unlink()
        return json.loads(p.stdout) if p.stdout else None

    require(ask("pwindow", items=rejoin_store.items(0), write=True) == {"saved": 5})
    require(
        command(
            "start",
            site,
            "shop",
            case,
            "10=A0,11=A1,12=A2,13=A3,14=A4",
            "4",
            "2",
            "--rejoin",
            "--approve",
        )
        is None
    )
    entry = meter_cli.inspect(db)
    require(entry["rejoin"] and entry["view"]["rows"] == [])
    require(entry["state"]["initial"] == [110000] * 5)
    deadline = entry["view"]["validUntil"]
    current = 0
    result = {"sessions": [], "carts": []}

    # No WP credentials in the SSE or agent process. Each request for one
    # guest cart is relayed only over this process's private pipes.
    for stage in ["first", "resume"] if case == "restart" else ["first"]:
        child = subprocess.Popen(
            [node, Path(__file__).with_suffix(".cjs"), "--lab", case, stage],
            cwd=root,
            env={"LANG": "C.UTF-8"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            while True:
                require(select.select([child.stdout], [], [], 30)[0])
                raw = child.stdout.readline()
                require(raw, "Group client terminated early")
                message = json.loads(raw)
                reply = True
                if "poll" in message:
                    current += 1
                    require(message["poll"] == current <= 2)
                    if current == 1:
                        require(
                            ask("pwindow", items=rejoin_store.items(1), write=True)
                            == {"saved": 5}
                        )
                    meter_cli.wait(deadline)
                    packet = command("poll")
                    view = meter_cli.inspect(db)["view"]
                    require(view["step"] == current and view["observedAt"] >= deadline)
                    deadline = view["validUntil"]
                    require(deadline - view["observedAt"] == 4000)
                    require(view["rows"] == packet[7] == ROWS)
                elif "quote" in message:
                    step, sku = message["quote"]
                    require(step == current and sku in rejoin_store.SKUS[:4])
                    receipt = ask("rest", id=ids[sku])
                    result["carts"].append([step, receipt])
                    reply = receipt
                elif message == {"stop": True}:
                    require(current == 2 and command("stop") is None)
                    require(meter_cli.inspect(db)["stopped"])
                else:
                    result["sessions"].append(message["session"])
                    require(child.wait(timeout=5) == 0)
                    break
                child.stdin.write(json.dumps(reply) + "\n")
                child.stdin.flush()
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()
            child.stdin.close()
            child.stdout.close()
    return result


def capture(cases=CASES):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    with meter_probe.store(with_runtime=True) as (ask, ids, _, runtime):
        meter_cli.wrapper(runtime["root"])
        data = {"versions": ask("versions"), "cases": {}}
        for case in cases:
            result = exercise(node, ask, ids, runtime, case)
            if "twice" not in cases:
                for session in result["sessions"]:
                    session.pop("bytes")
            print(case, result["sessions"], flush=True)
            data["cases"][case] = result
        data["orders"] = ask("orders")["count"]
        return data


def check(data):
    require(data["orders"] == 0 and tuple(data["cases"]) == CASES)
    require(data["versions"]["wordpress"] == "7.2")
    require(data["versions"]["woocommerce"] == "11.4.1")
    expected = [
        [1, "A0", "lost"],
        [1, "A1", "ok"],
        [1, "A2", "unbound"],
        [1, "A3", "ok"],
    ]
    retry = [[2, "A0", "ok"], [2, "A2", "ok"]]
    totals = {}
    for case in CASES:
        record = data["cases"][case]
        sessions = record["sessions"]
        require(len(sessions) == (2 if case == "restart" else 1))
        first = sessions[0]
        final = sessions[-1]
        require(first["resumed"] is None and final["stopped"] is True)
        if case == "restart":
            require(first["stopped"] is False and first["slots"] == final["resumed"])
            require(
                first["slots"]
                == [
                    [1, False, True],
                    [1, True, False],
                    [1, False, True],
                    [1, True, False],
                    [0, False, False],
                ]
            )
        need = expected if case == "once" else expected + retry
        calls = [q for s in sessions for q in s["quotes"]]
        require(calls == need)
        for (step, sku, _), (t, c) in zip(calls, record["carts"], strict=True):
            require(t == step)
            require(
                c
                == {
                    "status": "ready",
                    "sku": sku,
                    "count": 1,
                    "currency": "KRW",
                    "decimals": 0,
                    "coupon_applied": False,
                    "discount": 0,
                    "tax": 0,
                    "shipping": 3000,
                    "total": PRICES[int(sku[1])] + 3000,
                }
            )
        reports = [r for s in sessions for r in s["reports"]]
        require(
            reports
            == [
                [step, sku, PRICES[int(sku[1])] + 3000]
                for step, sku, why in calls
                if why == "ok"
            ]
        )
        require(
            all(s["peak"] == 1 and s["opens"] == len(s["received"]) for s in sessions)
        )
        require([n for s in sessions for n in s["sparse"]] == [5, 0])
        require(
            [s["received"] for s in sessions]
            == {"once": [[1]], "retry": [[1, 2]], "restart": [[1], [1, 2]]}[case]
        )
        require(
            final["slots"]
            == [
                [sum(q[1] == sku for q in calls), True, False]
                for sku in rejoin_store.SKUS
            ]
        )
        totals[case] = {
            "carts": len(calls),
            "reports": len(reports),
            "opens": sum(s["opens"] for s in sessions),
        }
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", action="store_true")
    mode.add_argument("--repeat", action="store_true")
    mode.add_argument("--twice", action="store_true")
    args = parser.parse_args()
    if args.capture or args.repeat:
        require(not args.capture or not OUT.exists())
        data = capture()
        check(data)
        encoded = (json.dumps(data, separators=(",", ":")) + "\n").encode()
        if args.capture:
            with OUT.open("xb") as file:
                file.write(encoded)
        else:
            require(encoded == OUT.read_bytes())
    raw = OUT.read_bytes()
    digest = sha256(raw).hexdigest()
    if not args.capture:
        require(digest == PIN)
    archived = json.loads(raw)
    print(digest, check(archived))
    if args.twice:
        # Additional live transport control, deliberately outside the pinned experiment.
        data = capture(("retry", "twice"))
        require(data["orders"] == 0 and data["versions"] == archived["versions"])
        retry = data["cases"]["retry"]
        baseline = retry["sessions"][0].pop("bytes")
        require(retry == archived["cases"]["retry"])
        trial = data["cases"]["twice"]
        [session] = trial["sessions"]
        sizes = session.pop("bytes")
        require(len(sizes) == 2 and 0 < sizes[1] < sizes[0])
        require(baseline == [sizes[0], sizes[0]])
        require(trial["carts"] == retry["carts"])
        require(session == retry["sessions"][0] | {"opens": 1})
        print("Reopened:", baseline, "same connection:", sizes)


if __name__ == "__main__":
    main()
