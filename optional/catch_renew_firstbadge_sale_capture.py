"""Bridge the networkless sale shop to a disposable local browser. Print safe traces."""

import json
import subprocess
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstbadge_sale_live as lab

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "optional/catch_renew_crossing_woo_run.sh"
SCREEN = SCRIPT.with_name("catch_renew_firstreturn_screen.cjs")
PLAN = ROOT / "research/catch-renew-firstbadge-sale-plan.ko.md"
need = lab.need


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            SCRIPT,
            SCREEN,
            PLAN,
            Path(__file__).resolve(),
            lab.auto.PLUGIN,
            ROOT / "tools/offerwatch_renew_firstbadge.py",
            ROOT / "optional/woo/runtime.py",
            ROOT / "optional/woo/bootstrap.php",
            *(
                ROOT / f"optional/catch_renew_firstbadge_{n}{s}"
                for n in ("manual", "auto", "sale")
                for s in (".php", "_live.py")
            ),
        )
    }


def command():
    mount = "--ro-bind tools /lab/tools"
    script = (
        SCRIPT.read_text()
        .replace("catch_renew_crossing_woo_live", "catch_renew_firstbadge_sale_live")
        .replace(
            mount,
            mount
            + " --ro-bind woocommerce/offerwatch-firstbadge /lab/woocommerce/offerwatch-firstbadge",
        )
    )
    return ["sh", "-c", script, str(SCRIPT)]


def send(proc, line):
    proc.stdin.write(line + "\n")
    proc.stdin.flush()


def show(screen, row):
    q = row["cart"]
    stop = int(
        datetime.fromisoformat(row["after"]["offer"]["validThrough"]).timestamp() * 1000
    )
    send(screen, '{"start":true}')
    need(json.loads(screen.stdout.readline()) == {"ready": True})
    row["at"] = lab.now()
    if (
        row["at"] < stop
        and q["status"] == 201
        and q["result"]["total"] <= lab.CAP
        and q["result"]["items"] == row["after"]["price"]
    ):
        for key in row["candidates"]:
            send(screen, json.dumps({"key": key, "amount": q["result"]["total"]}))
    send(screen, '{"end":true}')
    row["cards"] = json.loads(screen.stdout.readline())


def run():
    streams = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "text": True,
        "cwd": ROOT,
    }
    data = {"sources": sources(), "events": []}
    with (
        subprocess.Popen(["node", SCREEN], **streams) as screen,
        subprocess.Popen(command(), **streams) as shop,
    ):
        try:
            data.update(json.loads(screen.stdout.readline()))
            for line in shop.stdout:
                row = json.loads(line)
                if "cart" in row:
                    show(screen, row)
                data["events"].append(row)
                print(
                    row.get("name", next(iter(row))),
                    len(row.get("cards", [])),
                    flush=True,
                    file=sys.stderr,
                )
                send(shop, "ok")
            screen.stdin.close()
            need(shop.wait(timeout=30) == 0 and screen.wait(timeout=30) == 0)
        finally:
            for proc in (shop, screen):
                if proc.poll() is None:
                    proc.terminate()
    need(sources() == data["sources"])
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
