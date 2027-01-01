"""Check the two installed command-line programs together, across a stop and restart."""

import argparse
import json
import shlex
import signal
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from select import select

from . import lantern_tap_kit as kit
from . import lantern_tap_shop as shop
from .lantern_forecast_trial import exact
from .lantern_tap_run import ROOT, base, canonical, need, now
from .lantern_tap_trial import PIPE_SHA

FILE = ROOT / "results/measured/lantern-tap-pipe.json"


def signature():
    return {
        p: base.digest((ROOT / p).read_bytes())
        for p in (
            "optional/lantern_tap_pipe.py",
            "optional/lantern_tap_shop.py",
            "optional/lantern_tap.php",
            "tools/lantern_tap.py",
            "tools/lantern_tap_watch.py",
            "tools/lantern_peak.py",
            "tools/lantern_bell.py",
            "tools/lantern_tag_local.py",
        )
    }


def measure():
    need(kit.KIT.read_bytes() == kit.build()[2])
    with shop.isolated() as site, tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with zipfile.ZipFile(kit.KIT) as z:
            z.extractall(root)
        tools = root / kit.NAME / "tools"
        wp = root / "wp"
        wp.write_text(
            "#!/bin/sh\nexec "
            + shlex.join([*map(str, site.php), str(shop.wp.PHAR)])
            + ' "$@"\n'
        )
        wp.chmod(0o700)
        dev = [
            sys.executable,
            "-I",
            "-B",
            tools / "lantern_tap_watch.py",
            root / "user.db",
            "demo",
        ]
        feed = [
            sys.executable,
            "-I",
            "-B",
            tools / "lantern_tap.py",
            site.dir,
            "10",
            "--wp",
            wp,
        ]

        def client(*args, fail=False):
            result = subprocess.run(
                [*dev, *args],
                cwd=root,
                env=site.env,
                capture_output=True,
                check=False,
                timeout=10,
            )
            if fail:
                need(result.returncode == 2)
                return "held"
            result.check_returncode()
            return json.loads(result.stdout)

        @contextmanager
        def pipeline():
            with subprocess.Popen(
                feed, stdout=subprocess.PIPE, cwd=site.site, env=site.env
            ) as pub:
                try:
                    with subprocess.Popen(
                        [*dev, "stream"],
                        stdin=pub.stdout,
                        stdout=subprocess.PIPE,
                        cwd=root,
                        env=site.env,
                    ) as agent:
                        pub.stdout.close()

                        def read():
                            need(select([agent.stdout], [], [], 8)[0])
                            return json.loads(agent.stdout.readline())

                        try:
                            yield read
                        finally:
                            pub.send_signal(signal.SIGINT)
                            need(pub.wait(timeout=14) == 0)
                            need(agent.wait(timeout=5) == 0)
                finally:
                    if pub.poll() is None:
                        pub.terminate()

        data = {
            "sources": signature(),
            "plugin": base.digest(shop.plugin.package()),
            "times": [],
        }

        def change(fee):
            start = now()
            result = site.apply(95000, fee, 200000, "auto")
            data["times"].append([start, fee, result["done"], now()])

        def confirm(num):
            proof = root / "proof.json"
            after = site.cart()["after"]
            data.setdefault("carts", []).append(after)
            proof.write_bytes(canonical({"shop": "demo", "seq": num, "cart": after}))
            return [client("confirm", proof), client("confirm", proof, fail=True)]

        change(7000)
        data["joined"] = client("join", "ShopTrial", "10", "LOC01", "100000")
        with pipeline() as read:
            data["initial"] = read()
            change(5000)
            data["first"] = read()
            data["confirmed"] = confirm(2)
        with pipeline() as read:
            data["duplicate"] = read()
            change(4000)
            data["inside"] = read()
        change(3000)
        with pipeline() as read:
            data["offline"] = read()
        change(6000)
        with pipeline() as read:
            # No notification for an increase. Wait for the seller journal
            # before starting the next manager request.
            import sqlite3
            import time
            from contextlib import closing

            with closing(sqlite3.connect(site.dir / "tap.sqlite")) as db:
                for _ in range(160):
                    stored = json.loads(
                        db.execute("SELECT body FROM state").fetchone()[0]
                    )
                    if stored["fee"] == 6000:
                        break
                    time.sleep(0.05)
            need(stored["fee"] == 6000)
            data["rise"] = stored["rev"]
            change(2000)
            data["again"] = read()
            data["accepted"] = confirm(5)
        data["withdrawn"] = client("withdraw")
        data["after_stop"] = client("confirm", root / "proof.json", fail=True)
        data["orders"] = site.apply("orders")
        return data


def verify(path=None):
    raw = (path or FILE).read_bytes()
    if not path:
        exact(base.digest(raw), PIPE_SHA)
    d = json.loads(raw)
    need(raw == canonical(d))
    exact(d["sources"], signature())
    exact(d["plugin"], base.digest(shop.plugin.package()))
    exact(d["orders"], {"count": 0})
    exact(d["joined"], {"watching": True})
    exact(d["withdrawn"], {"watching": False})
    exact(d["after_stop"], "held")
    exact(d["rise"], 5)
    last = 0
    for row, want in zip(d["times"], [7000, 5000, 4000, 3000, 6000, 2000], strict=True):
        t, fee, done, end = row
        need(last <= t <= done <= end)
        exact(fee, want)
        last = end
    for key, n, decision in [
        ("initial", 1, "start"),
        ("first", 2, "entered"),
        ("duplicate", 2, "duplicate"),
        ("inside", 3, "inside"),
        ("offline", 4, "inside"),
        ("again", 5, "entered"),
    ]:
        exact(d[key], {"decision": decision, "seq": n, "check": decision == "entered"})
    for key, total, receipt in zip(
        ("confirmed", "accepted"), (100000, 97000), d["carts"], strict=True
    ):
        amount = shop.tap.peak.core.cart.receipt(receipt)
        exact(
            [receipt["id"], amount["sku"], amount["unit"], amount["total"]],
            [10, "LOC01", 95000, total],
        )
        exact(d[key], [{"sku": "LOC01", "matched_krw": total}, "held"])
    return [
        d[k] for k in ("first", "duplicate", "inside", "offline", "again", "after_stop")
    ]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", type=Path)
    args = p.parse_args()
    if args.measure:
        need(not args.measure.exists())
        result = measure()
        with args.measure.open("xb") as f:
            f.write(canonical(result))
    print(verify(args.measure))
