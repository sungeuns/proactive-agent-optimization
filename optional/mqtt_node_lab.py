"""Run isolated clean-session Node-RED trials against one private loopback broker per arm."""

import argparse
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FLOW = ROOT / "examples/mqtt-node/flow.json"
OUT = ROOT / "results/mqtt-node.json"
CROSS = OUT.with_name("mqtt-node-restart.json")
CHECKED = OUT.with_name("mqtt-node-checkpoint.json")
CHECK_FLOW = FLOW.with_name("checkpoint.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
TOPIC = "offerwatch/demo/LAMP"


def wait(process, condition, log):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline and process.poll() is None:
        if condition():
            return
        time.sleep(0.025)
    raise RuntimeError("Timeout or child exited: " + log.read_text()[-1000:])


@contextmanager
def running(cmd, work, env, log, *, crash=False):
    with log.open("ab") as file:
        proc = subprocess.Popen(
            cmd,
            cwd=work,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=file,
            stderr=subprocess.STDOUT,
        )
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
            if proc.returncode != (-signal.SIGKILL if crash else 0):
                raise RuntimeError(
                    f"Local child failed ({proc.returncode}): "
                    + log.read_text()[-1000:]
                )


def arm(root, mode, usr, modules, *, holdout):
    work = root / mode
    work.mkdir()
    env = {
        "HOME": str(work),
        "TMPDIR": str(work),
        "PATH": "/usr/bin:/bin",
        "LD_LIBRARY_PATH": str(usr / "lib/x86_64-linux-gnu"),
    }
    node_env = {
        "HOME": str(work),
        "TMPDIR": str(work),
        "PATH": "/usr/bin:/bin",
        "NODE_PATH": str(modules),
        "NODE_RED_DISABLE_TELEMETRY": "true",
    }
    if mode == "checkpoint":
        node_env["OFFERWATCH_DISK_READY"] = "1"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    config = work / "broker.conf"
    broker_log = work / "broker.log"
    config.write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\nlog_dest file {broker_log}\nlog_type all\nconnection_messages true\n"
    )
    flow = json.loads((CHECK_FLOW if mode == "checkpoint" else FLOW).read_text())
    for n in flow:
        if n["type"] == "mqtt-broker":
            n["port"] = port
        elif n["type"] == "tab":
            n["disabled"] = False
    (work / "flows.json").write_text(json.dumps(flow))
    trace = work / "observed.jsonl"
    log = work / "red.log"
    trace.touch()
    broker_log.touch()
    result = []
    future = int(time.time()) + 7200
    past = future - 7300

    def read():
        return [json.loads(line) for line in trace.read_text().splitlines()]

    def publish(
        label,
        rev=None,
        amount=95000,
        *,
        retain=True,
        state="live",
        expired=False,
        sku="LAMP",
        raw=None,
    ):
        command = [
            usr / "bin/mosquitto_pub",
            "-V",
            "mqttv311",
            "-h",
            "127.0.0.1",
            "-p",
            port,
            "-t",
            TOPIC,
            "-q",
            "1",
        ]
        if retain:
            command.append("-r")
        if raw is None and rev is not None:
            raw = json.dumps(
                {
                    "sku": sku,
                    "rev": rev,
                    "state": state,
                    "amount": amount,
                    "end": past if expired else future,
                },
                separators=(",", ":"),
            )
        if raw is None:
            command.append("-n")
        else:
            command.extend(["-m", raw])
        size = len(read())
        subprocess.run(
            command, cwd=work, env=env, timeout=4, check=True, capture_output=True
        )
        record(label, size, active is not None)

    def record(label, size, expect):
        if expect:
            wait(active, lambda: len(read()) > size, log)
        else:
            time.sleep(0.25 if active else 0.02)
        changes = read()[size:]
        if len(changes) != int(expect):
            raise ValueError("Unexpected delivery count: " + label)
        result.append([label, changes[0] if changes else None])
        print(mode, label, changes, flush=True)

    @contextmanager
    def client(label, expect=True, *, crash=False):
        nonlocal active
        size = len(read())
        token = "Sending SUBACK to owagentdemo"
        acks = broker_log.read_text().count(token)
        with running(
            [shutil.which("node"), SCRIPT, work, mode, port],
            work,
            node_env,
            log,
            crash=crash,
        ) as child:
            active = child
            wait(child, lambda: broker_log.read_text().count(token) > acks, log)
            record(label, size, expect)
            yield
            if crash:
                # Only the child process created for this test in this block.
                child.kill()
                child.wait(timeout=5)
        active = None

    active = None
    server_log = work / "mosquitto.log"
    with running(
        [usr / "sbin/mosquitto", "-c", config], work, env, server_log
    ) as server:
        wait(
            server,
            lambda: "mosquitto version 2.0.22 running" in broker_log.read_text(),
            server_log,
        )
        disk = []
        if holdout:
            context = work / "context" / "5bad76ce00000000" / "5bad76ce00000003.json"

            def saved():
                return json.loads(context.read_bytes()) if context.is_file() else {}

            publish("seed", 1, 90000)
            with client("boot"):
                pass
            disk.append(saved())
            with client("first_restart", crash=True):
                publish("before_flush", 2, 92000)
            disk.append(saved())
            with client("after_early_crash", crash=True):
                wait(active, lambda: saved() == {"lastRev": 2}, log)
            disk.append(saved())
            with client("after_late_crash"):
                pass
            publish("absent_live", 3, 91000)
            publish("absent_withdraw", 4, 0, state="withdrawn", expired=True)
            publish("absent_clear")
            with client("lost_withdraw", expect=False):
                publish("late_when_cleared", 3, 91000, retain=False)
            publish("next_live", 5, 91000)
            publish("next_withdraw", 6, 0, state="withdrawn", expired=True)
            with client("visible_withdraw"):
                publish("late_when_preserved", 5, 91000, retain=False)
            disk.append(saved())
        else:
            publish("before_one", 1, 120000)
            publish("before_two", 2)
            with client("first"):
                pass
            with client("restart"):
                publish("over", 3, 105000)
                publish("renew", 4, 94000)
                publish("repeat", 4, 94000)
                publish("old", 3, retain=False)
                publish("wrong_sku", 99, sku="OTHER", retain=False)
                publish("malformed", raw="{", retain=False)
                publish("expired", 5, expired=True)
                publish("old_after_end", 4, retain=False)
                publish("live", 6, 93000)
            publish("offline_live", 7, 92000)
            publish("offline_close", 8, 0, state="withdrawn", expired=True)
            publish("not_saved", 9, 91000, retain=False)
            with client("resume"):
                publish("old_after_close", 7, 92000, retain=False)
            publish("next", 9, 91000)
            with client("resume_next"):
                pass
            publish("clear_offline")
            with client("restart_empty", expect=False):
                publish("replay_after_clear", 7, 92000, retain=False)
                publish("new_after_clear", 10, 90000)
                publish("clear_online")
                publish("old_after_empty", 9, 91000, retain=False)
            with client("empty_again", expect=False):
                publish("fresh", 11, 89000, retain=False)
        if len(read()) != sum(row[1] is not None for row in result):
            raise ValueError("Unaccounted MQTT event")
        subscriptions = broker_log.read_text().count("Sending SUBACK to owagentdemo")
    return {"subscriptions": subscriptions, "events": result} | (
        {"disk": disk} if holdout else {}
    )


def run(usr, modules, holdout, checkpoint):
    if (
        not all(p.resolve().is_relative_to("/tmp") for p in (usr, modules))
        or os.getuid() == 0
    ):
        raise ValueError("Expect temporary unprivileged dependencies")
    versions = {
        n: json.loads((modules / n / "package.json").read_bytes())["version"]
        for n in ("node-red", "@node-red/nodes", "mqtt")
    }
    versions["node"] = subprocess.check_output(["node", "-v"], text=True).strip()
    versions["mosquitto"] = "2.0.22"
    modes = (
        ("checkpoint",) if checkpoint else ("file",) if holdout else ("memory", "file")
    )
    sample = CHECK_FLOW if checkpoint else FLOW
    with TemporaryDirectory(prefix="ow-nodered-", dir="/tmp") as tmp:
        return {
            "versions": versions,
            "flow_sha256": hashlib.sha256(sample.read_bytes()).hexdigest(),
            "arms": {
                mode: arm(Path(tmp), mode, usr, modules, holdout=holdout)
                for mode in modes
            },
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--usr", required=True, type=Path)
    cli.add_argument("--modules", required=True, type=Path)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--verify", action="store_true")
    cli.add_argument("--holdout", action="store_true")
    cli.add_argument("--checkpoint", action="store_true")
    args = cli.parse_args()
    target = CHECKED if args.checkpoint else CROSS if args.holdout else OUT
    data = run(args.usr, args.modules, args.holdout or args.checkpoint, args.checkpoint)
    text = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.measure:
        with target.open("x") as stream:
            stream.write(text)
    elif target.read_text() != text:
        raise ValueError("Reproduction differs")
