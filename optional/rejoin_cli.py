"""Manual, disposable WP-CLI -> SQLite -> loopback agent -> one guest cart."""

import json
import select
import shutil
import subprocess
from pathlib import Path

from tools.sale_times import require

from . import meter_cli, meter_probe, rejoin_store


def main():
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    with meter_probe.store(with_runtime=True) as (ask, ids, _, runtime):
        root = runtime["root"]
        site = root / "wordpress"
        target = root / "private"
        db = target / "merchant.sqlite"
        cfg = site / "wp-config.php"
        meter_cli.wrapper(root)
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

        # The loopback reader receives no WordPress environment. The only
        # guest cart operation is requested over this private, anonymous pipe.
        child = subprocess.Popen(
            [node, Path(__file__).with_suffix(".cjs"), "--lab"],
            cwd=root,
            env={"LANG": "C.UTF-8"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        checks = []

        def exchange(message):
            child.stdin.write(json.dumps(message) + "\n")
            child.stdin.flush()
            require(select.select([child.stdout], [], [], 20)[0])
            return json.loads(child.stdout.readline())

        try:
            deadline = 0
            for step, fee in enumerate((3000, 3000, 3000, 6000, 3000)):
                # Keep A1 unchanged on step 3 so the only new policy is shipping.
                items = rejoin_store.items(2 if step == 3 else step)
                ask("terms", cost=fee, threshold=100000)
                require(ask("pwindow", items=items, write=True) == {"saved": 5})
                if step:
                    meter_cli.wait(deadline)
                    packet = command("poll")
                else:
                    packet = command(
                        "start",
                        site,
                        "shop",
                        "winter",
                        "10=A0,11=A1,12=A2,13=A3,14=A4",
                        "3",
                        "2",
                        "--rejoin",
                        "--approve",
                    )
                entry = meter_cli.inspect(db)
                view = entry["view"]
                require(entry["rejoin"] and not entry["stopped"])
                require(view["step"] == step and view["observedAt"] >= deadline)
                deadline = view["validUntil"]
                require(deadline - view["observedAt"] == 3000)
                rows = [
                    [x["sku"], str(x["price"]), str(x["price"] + fee)]
                    for x in items
                    if x["price"] < 110000 and x["stock"]
                ]
                require(view["rows"] == rows)
                if step in (1, 2):
                    require(packet[3] == step and packet[7] == rows)
                else:
                    require(packet is None)
                answer = exchange(step)
                if step == 4:
                    require(answer == {"quote": "A0", "step": 4} and not checks)
                    checks.append(step)
                    receipt = ask("rest", id=ids["A0"])
                    answer = exchange(receipt)
                require(answer["step"] == step and answer["slack"] > 0)
                require(answer["candidate"] == ("100000" if step == 4 else None))
                print(answer, flush=True)
            require(checks == [4] and command("stop") is None)
            require(meter_cli.inspect(db)["stopped"])
            require(exchange("stop") == {"stopped": True, "restored": None})
            require(child.wait(timeout=5) == 0)
            require(ask("orders")["count"] == 0)
            print("one quote, one candidate, no replay, stop received, zero orders")
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()
            child.stdin.close()
            child.stdout.close()


if __name__ == "__main__":
    main()
