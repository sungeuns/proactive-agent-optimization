"""Local invalidation experiment. Real Swift ZIP and Woo cart, in-memory display only."""

import argparse
import hashlib
import json
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import tools
from tools.sale_times import require, unique

from . import swift_faults as f

OUT = f.OUT.with_name("swift-revoke.json")
GATE = f.kit.ROOT / "tools/swift_display.py"
CASES = {"control": ("control", "none", False)}
for phase in ("reply", "visible"):
    for change in ("plus_one", "reset"):
        for link in ("receive", "drop"):
            CASES[f"{phase}_{change}_{link}"] = (phase, change, link == "receive")
    CASES[f"{phase}_stop"] = (phase, "stop", True)


def trial(s, gate_type, folder, command, server):
    def factory(origin):
        return s.c.HTTPS(origin, server.lab)

    policy = {
        "origin": s.c.LAB,
        "item": [11, "LEAD-B", 100000],
        "shipping": 2500,
        "budget": 1,
        "reads": 2,
        "interval": 1,
        "cadence": 3,
        "until": int(time.time()) + 150,
    }
    due = []
    for name in CASES:
        s.begin(folder / name, policy)
        first = s.tick(folder / name, factory)
        require(first["state"] == "regular" and first["spent"] == 0)
        due.append(first["next"])
    require([r["status"] for r in server.metrics] == [200] * len(due))
    time.sleep(max(0, max(due) / 1000 + 0.05 - time.time()))
    start = int(time.time())

    def sale(unit):
        data = command("sale", start=start, end=start + 100, unit=unit)
        require(data["price"] == unit and data["on_sale"])
        return data

    def run(name, stage, action, deliver):
        home = folder / name
        gate = gate_type(policy)
        row, events = {}, []
        before = len(server.metrics)

        def mutate():
            if action == "stop":
                require(s.stop(home)["state"] == "stopped")
                events.append("stop")
            else:
                change = sale(97501) if action == "plus_one" else command("reset")
                require(change["on_sale"] is (action == "plus_one"))
                require(change["updates"] and type(change["price"]) is int)
                row["saved_unit"] = change["price"]
                row["update_hooks"] = len(change["updates"])
                row["active_hints"] = len(change["capture"])
                events.append("save")
            if deliver:
                events.append("invalidate")
                gate.invalidate()
                gate.invalidate()  # A duplicated cancellation must not close another display.
            else:
                events.append("drop")

        def post(fetch, key, payload):
            raw = s.post(fetch, key, payload)
            require(
                f.receive(raw)
                == {
                    "subcodes": [200, 201],
                    "address_applied": True,
                    "amounts": [97500, 2500, 100000],
                }
            )
            events.append("reply")
            if stage == "reply" and action != "stop":
                mutate()
            return raw

        def send(payload):
            require("send" not in events)
            require(
                set(payload)
                == {"sku", "total", "as_of_s", "hide_by", "timeout_ms", "basis"}
            )
            require(payload["sku"] == "LEAD-B" and payload["total"] == 100000)
            require(
                payload["basis"] == "cart_response"
                and payload["as_of_s"] == result["proof"]["read"]
            )
            require(
                payload["hide_by"] == alert["hide_by"] and payload["timeout_ms"] > 0
            )
            events.append("send")
            return 73

        def close(handle):
            require(handle == 73 and "send" in events and "close" not in events)
            events.append("close")

        marker = gate.start()
        result = s.tick(home, factory, _send=post)
        (alert,) = result["alerts"]
        require(result["state"] == "checked" and result["page"]["unit"] == 97500)
        require(result["reads"] == 2 and result["spent"] == 1)
        row["candidate"] = alert["total"]
        events.append("candidate")
        # Stop after Swift has produced its candidate, so only the display gate can suppress it.
        if stage == "reply" and action == "stop":
            mutate()
        row["shown"] = gate.show(marker, result, send, close)
        require(row["shown"] is ("send" in events))
        if stage == "visible":
            mutate()
        gate.poll()
        require(s.c.millis() < alert["hide_by"])
        row["events"] = events.copy()
        row["open"] = "send" in events and "close" not in events
        row["duplicate"] = gate.show(marker, result, send, close)
        require(row["events"] == events)
        row["http"] = [r["status"] for r in server.metrics[before:]]
        gate.invalidate()  # End the simulation after snapshotting, including the dropped cases.
        return row

    rows = {}
    sale(97500)
    for name, (stage, action, deliver) in CASES.items():
        rows[name] = run(name, stage, action, deliver)
        if action in ("plus_one", "reset"):
            sale(97500)
    return {
        "zip_sha256": f.SHA,
        "gate_sha256": digest(),
        "regular_reads": len(due),
        "cases": rows,
    }


def digest():
    return hashlib.sha256(GATE.read_bytes()).hexdigest()


def measure():
    path = f.archive()
    initial = digest()
    with (
        patch.object(tools, "__path__", [str(path) + "/tools", *tools.__path__]),
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
    ):
        from tools import swift as s
        from tools import swift_display as display

        from . import swift_store as lab

        require(Path(display.__file__) == GATE)
        for module in (s, s.c, s.native, s.a, s.sprint):
            require(module.__file__.startswith(str(path) + "/tools/"))
        folder = Path(tmp)
        cart = folder / "cart.php"
        with zipfile.ZipFile(path) as z:
            cart.write_bytes(z.read(f.kit.PLUGIN))
        with lab.store(cart, folder, ("batch",)) as (_, _read, cmd, _secret, servers):
            result = trial(s, display.Gate, folder, cmd, servers["batch"])
        require(initial == result["gate_sha256"])
        return result


def audit(data):
    require(set(data) == {"zip_sha256", "gate_sha256", "regular_reads", "cases"})
    require(data["zip_sha256"] == f.SHA and data["gate_sha256"] == digest())
    require(type(data["regular_reads"]) is int and data["regular_reads"] == len(CASES))
    require(set(data["cases"]) == set(CASES))
    for name, (stage, action, deliver) in CASES.items():
        changed = action in ("plus_one", "reset")
        shown = not (stage == "reply" and deliver)
        update = ["save" if changed else "stop", "invalidate" if deliver else "drop"]
        events = ["reply"]
        if changed and stage == "reply":
            events.extend(update)
        events.append("candidate")
        if action == "stop" and stage == "reply":
            events.extend(update)
        if shown:
            events.append("send")
        if stage == "visible":
            events.extend(update)
            if deliver:
                events.append("close")
        wanted = {
            "http": [200, 200, 207],
            "candidate": 100000,
            "shown": shown,
            "open": shown and not deliver,
            "events": events,
            "duplicate": False,
        }
        if changed:
            wanted.update(
                saved_unit=97501 if action == "plus_one" else 111000,
                update_hooks=1,
                active_hints=int(action == "plus_one"),
            )
        require(
            json.dumps(data["cases"][name], sort_keys=True)
            == json.dumps(wanted, sort_keys=True),
            name,
        )
    return data


def report():
    f.archive()
    return audit(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        result = audit(measure())
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(report()))
