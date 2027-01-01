"""Exercise the seller archive with disposable Woo, loopback TLS and guest carts."""

import argparse
import hashlib
import json
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tools import board, card_kit, publish_board
from tools.sale_times import require

from . import parcel_live as trial
from . import pin_live as lab

PATH = Path(__file__).resolve().parents[1] / "results/board-publish.json"
HOST = "offerwatch.invalid"
IDS = [10, 11, 12]


def files(folder):
    contents = {
        suffix: (folder / f"offerwatch-board.{suffix}").read_bytes().decode()
        for suffix in ("html", "txt", "json")
    }
    require(len(list(folder.iterdir())) == 3)
    return contents


def grade(data):
    """Check the archived outputs against the fixed seed and independent guest carts."""
    require("subject=CN=" + HOST in data["tls"] and "DNS:" + HOST in data["tls"])
    require(data["failed_ca"] == {"exit": 1, "gets": 0, "preserved": True})
    require(data["orders"] == 0 and data["distinct_checks"] == 3)
    require(data["terms"] == {"fee": 3000, "minimum": 100000, "before_coupon": False})
    steps = data["steps"]
    require(len(steps) == 3)
    require(steps[1]["observed"] <= data["changed_at"] < steps[2]["at"])
    require(steps[2]["at"] - steps[1]["at"] >= 9800)
    require(steps[0]["read"] < steps[1]["read"] < steps[2]["read"])
    for n, step in enumerate(steps):
        require(step["cli"] == {"round": [1, 1, 2][n], "rows": 3})
        require(step["gets"] == 1 and step["include"] == IDS and step["echo"])
        require(step["at"] <= step["prepared"] <= step["observed"])
        require(0 <= step["observed"] - step["read"] * 1000 <= 15000)
        require(step["read"] < data["until"] <= step["read"] + 86400)
        charge = 3000 if n == 2 else 4000
        rows = [
            [10, "PARCEL-01", 111000, 0, data["until"]],
            [11, "PARCEL-02", 111000, 0, data["until"]],
            [12, "PARCEL-03", 97000, charge, data["until"]],
        ]
        value = {
            "format": "offerwatch-kr-1",
            "origin": "https://" + HOST,
            "read": step["read"],
            "rows": rows,
        }
        out = step["files"]
        require(set(out) == {"json", "html", "txt"})
        require(
            json.loads(out["json"]) == value
            and out["json"].encode() == board.encode(value)
        )
        require(
            out["html"].encode() == board.visible(value)
            and out["txt"].encode() == board.visible(value, False)
        )
        require("<pre>" + out["txt"].rstrip("\n") + "</pre>" in out["html"])
        require(
            [line.split("\t") for line in out["txt"].splitlines()[2:]]
            == [list(map(str, r)) for r in rows]
        )
        for row, obs in zip(rows, step["carts"], strict=True):
            cart = obs["cart"]
            require(step["observed"] <= obs["at"] <= obs["end"])
            if n < 2:
                require(obs["end"] <= data["changed_at"])
            require(
                obs["id"] == row[0]
                and cart["sku"] == row[1]
                and cart["status"] == "ready"
            )
            require(
                cart["count"] == 1
                and not cart["coupon_applied"]
                and cart["currency"] == "KRW"
                and cart["decimals"] == cart["discount"] == cart["tax"] == 0
            )
            require(cart["shipping"] == row[3] and cart["total"] == sum(row[2:4]))
    return [s["carts"][-1]["cart"]["total"] for s in steps]


def measure():
    with tempfile.TemporaryDirectory() as tmp, trial.shop() as (ask, index, approval):
        root = Path(tmp)
        folder = root / "public"
        folder.mkdir()
        other = root / "other"
        other.mkdir()
        lab.tls(other)
        package = card_kit.package()
        archive = root / "OfferWatch-Card.zip"
        archive.write_bytes(package)
        require([index["rows"][f"PARCEL-{i:02}"]["id"] for i in range(1, 4)] == IDS)
        steps = []
        checks = set()
        data = {
            "steps": steps,
            "zip_sha256": hashlib.sha256(package).hexdigest(),
            "extension_sha256": trial.digest(),
            "until": approval["until"],
            "transport": "loopback TLS, HTTP to HTTPS scheme projection only, Woo REST dispatched in PHP",
        }
        with lab.relay(ask, IDS, root, delivery=True) as (port, _, traffic, changed):
            cert = root / "cert.pem"
            data["tls"] = subprocess.check_output(
                [
                    "openssl",
                    "x509",
                    "-in",
                    cert,
                    "-noout",
                    "-subject",
                    "-nameopt",
                    "RFC2253",
                    "-ext",
                    "subjectAltName",
                ],
                text=True,
            )
            cmd = [
                sys.executable,
                "-I",
                "-B",
                archive,
                "publish",
                HOST,
                ",".join(map(str, IDS)),
                folder,
                "--port",
                str(port),
                "--ca",
                cert,
            ]
            opts = {
                "cwd": root,
                "env": {
                    "HOME": tmp,
                    "TMPDIR": tmp,
                    "LANG": "C.UTF-8",
                    "PATH": "/usr/bin:/bin",
                },
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
            }

            def capture(message):
                out = files(folder)
                seen = lab.now()
                require(len(traffic) == len(steps) + 1 and not changed)
                call = traffic[-1]
                args = parse_qs(urlsplit(call["path"]).query)
                require(
                    args["_fields"] == [publish_board.FIELDS]
                    and args["per_page"] == ["100"]
                )
                require(
                    not any(call[k] for k in ("cookie", "authorization", "referrer"))
                )
                mark = args["offerwatch_check"][0]
                checks.add(mark)
                value = board.build(call["rows"], mark, seen // 1000)
                require(json.loads(out["json"]) == value)
                steps.append(
                    {
                        "at": call["at"],
                        "prepared": call["prepared"],
                        "observed": seen,
                        "bytes": call["bytes"],
                        "gets": len(traffic) - len(steps),
                        "include": list(map(int, args["include"][0].split(","))),
                        "echo": all(
                            p["extensions"]["offerwatch-delivery"]["check"] == mark
                            for p in call["rows"]
                        ),
                        "read": value["read"],
                        "cli": json.loads(message),
                        "files": out,
                        "carts": trial.carts(ask, IDS),
                    }
                )

            once = subprocess.run(cmd, timeout=10, check=True, **opts)
            require(not once.stderr)
            capture(once.stdout)
            # Force a distinct read second so even the unchanged refresh is observable.
            time.sleep(1.05)
            with subprocess.Popen(cmd + ["--rounds", "2"], **opts) as child:
                try:
                    require(select.select([child.stdout], [], [], 7)[0])
                    # A flushed completion record follows the last file replacement.
                    capture(child.stdout.readline())
                    data["terms"] = ask("terms", cost=3000, threshold=100000)
                    data["changed_at"] = lab.now()
                    line, err = child.communicate(timeout=17)
                    require(child.returncode == 0 and not err)
                    capture(line)
                finally:
                    if child.poll() is None:
                        child.kill()
            n = len(traffic)
            failed = subprocess.run(
                cmd[:-1] + [other / "cert.pem"], timeout=10, check=False, **opts
            )
            require(not failed.stdout and failed.stderr)
            data["failed_ca"] = {
                "gets": len(traffic) - n,
                "exit": failed.returncode,
                "preserved": steps[-1]["files"] == files(folder),
            }
            data["distinct_checks"] = len(checks)
            data["orders"] = ask("orders")["count"]
            require(
                all(
                    mark not in json.dumps(data) and mark.encode() not in failed.stderr
                    for mark in checks
                )
            )
            return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    fresh = cli.parse_args().measure
    report = measure() if fresh else json.loads(PATH.read_text())
    print(grade(report))
    if fresh:
        PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
