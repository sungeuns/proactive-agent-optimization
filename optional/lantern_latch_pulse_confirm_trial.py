"""Replay the model's actual proposals and count database connections by process."""

import json
import os
import select
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from tools import lantern_latch_pulse_assistant as a
from tools import lantern_latch_pulse_continuous as live
from tools.sale_times import require, unique

from . import lantern_latch_pulse_assistant_kit as kit
from . import lantern_latch_pulse_assistant_trial as trial
from . import lantern_latch_pulse_choose as q
from . import lantern_latch_pulse_native as native

STEM = "lantern-latch-pulse-confirm"
PLAN = q.ROOT / "research" / (STEM + "-plan.ko.md")
PLAN_SHA = "0fe84e592f57ceb04223884f1d25026c9ee62d8d11a631f0256049df85cdaa28"
SHA = "42e91e0152aa1afa4170a6e3775feec26a088a0c44e9de0e399e095a27b6e1ad"
FILE = q.BASE / (STEM + ".json")
PIN = "cb01f0c122df374a9aa28524c1c4d93526ccc22c7b8c090992369f9bc9f071af"
POLICIES = ("before", "unsupported", "reject", "approve", "ideal", "one_error")
ALLOW = {"action": "accept", "content": {"review": True}}
MARKER = """
import sys,os,runpy
def audit(event,args):
    if event=='sqlite3.connect':
        name=str(args[0]).split('?')[0].rsplit('/',1)[-1]
        os.write(2,{'agent.db':b'A','shop.db':b'S'}.get(name,b'!'))
sys.addaudithook(audit)
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name='__main__')
"""


def proposals():
    corpus = q.rows()
    out = []
    for (arm, rev, i, _), answer in zip(
        native.tasks(), native.read()["outputs"], strict=True
    ):
        if arm == "local" and trial.classify(corpus[i]["lang"], answer)[0] == "resume":
            out.append((i, rev, corpus[i]["kind"] == "resume"))
    require(len(out) == len(set(out)) == 29 and sum(x[2] for x in out) == 18)
    return out


def setup(folder):
    source, device = folder / "shop.db", folder / "agent.db"
    now = int(time.time())

    def stamp(delta):
        return datetime.fromtimestamp(now + delta, UTC).isoformat()

    for offset, amount in ((-3, 102000), (-1, 99000)):
        csv = (
            "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
            f"MINT,120000 KRW,{amount - 4000} KRW,{stamp(-120)}/{stamp(600)},KR:::4000 KRW,in_stock,{stamp(offset)}\n"
        )
        live.capture(source, "Cafe", csv.encode())
        if offset == -3:
            live.enroll(device, source, "Cafe", {"MINT": 100000})
    return (source, device)


@contextmanager
def isolated(blob):
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch).resolve()
        archive = folder / "kit.zip"
        archive.write_bytes(blob)
        dbs = setup(folder)
        before = [path.read_bytes() for path in dbs]
        argv = [
            sys.executable,
            "-I",
            "-B",
            "-c",
            MARKER,
            str(archive),
            "serve",
            "--source",
            "shop.db",
            "--device",
            "agent.db",
            "--series",
            "Cafe",
        ]
        with (
            tempfile.TemporaryFile(dir=folder) as audit,
            subprocess.Popen(
                argv,
                cwd=folder,
                env={"HOME": scratch, "TMPDIR": scratch, "PATH": "/usr/bin:/bin"},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=audit,
                bufsize=0,
            ) as proc,
        ):

            def send(msg):
                proc.stdin.write(q.canonical({"jsonrpc": "2.0", **msg}))
                proc.stdin.flush()

            def receive():
                require(bool(select.select([proc.stdout], [], [], 5)[0]))
                line = proc.stdout.readline(a.LIMIT + 1)
                require(len(line) <= a.LIMIT and line.endswith(b"\n"))
                return json.loads(line, object_pairs_hook=unique)

            def observed(n):
                require(os.pread(audit.fileno(), 4096, 0) == b"AS" * n)

            try:
                yield send, receive, observed
                proc.stdin.close()
                require(proc.wait(timeout=5) == 0 and not proc.stdout.read(1))
                require([path.read_bytes() for path in dbs] == before)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def apply(policy, modern, rows):
    prior = policy == "before"
    blob = kit.baseline() if prior else kit.build()
    require(q.digest(blob) == (trial.REVISED_ZIP if prior else SHA))
    info = {"name": "synthetic", "version": "1"}
    caps = {} if policy == "unsupported" else {"elicitation": {"form": {}}}
    meta = (
        {
            "_meta": {
                a.KEY + "protocolVersion": a.MODERN,
                a.KEY + "clientCapabilities": caps,
                a.KEY + "clientInfo": info,
            }
        }
        if modern
        else {}
    )
    with isolated(blob) as (send, receive, observed):

        def rpc(seq, method, **args):
            send({"id": seq, "method": method, "params": {**meta, **args}})
            return receive()

        if not modern:
            init = rpc(
                0,
                "initialize",
                protocolVersion=a.LEGACY,
                capabilities=caps,
                clientInfo=info,
            )
            require(init["result"]["protocolVersion"] == a.LEGACY)
            send({"method": "notifications/initialized"})
        tools = rpc(1, "tools/list")["result"]["tools"]
        require(len(tools) == 1 and tools[0]["name"] == q.TITLE)
        observed(0)
        counts = Counter()
        for number, (_, _, target) in enumerate(rows):
            key = number * 5 + 10
            call = {"name": q.TITLE, "arguments": {}}
            response = rpc(key, "tools/call", **call)
            approved = (
                prior
                or policy == "approve"
                or (
                    policy in ("ideal", "one_error")
                    and (target or (policy == "one_error" and not counts["unrelated"]))
                )
            )
            if not prior and policy != "unsupported":
                observed(counts["reads"])
                counts["forms"] += 1
                decision = ALLOW if approved else {"action": "decline"}
                if modern:
                    form = response["result"]["inputRequests"]["confirm"]
                    state = response["result"]["requestState"]
                    require(
                        response["id"] == key
                        and response["result"]["resultType"] == "input_required"
                    )
                    key += 1
                    response = rpc(
                        key,
                        "tools/call",
                        **call,
                        requestState=state,
                        inputResponses={"confirm": decision},
                    )
                else:
                    form = response
                    send({"id": form["id"], "result": decision})
                    response = receive()
                require(
                    form["method"] == "elicitation/create"
                    and form["params"]["requestedSchema"]["required"] == ["review"]
                )
            require(response["id"] == key)
            result = response["result"]
            if approved:
                require(
                    result["isError"] is False
                    and result["structuredContent"] == a.reply("needs_verification")
                )
                counts["reads"] += 1
                counts["intended" if target else "unrelated"] += 1
            else:
                require(result["isError"] is True and "structuredContent" not in result)
            observed(counts["reads"])
            if not prior and policy != "unsupported":
                if modern:
                    retry = rpc(
                        key + 1,
                        "tools/call",
                        **call,
                        requestState=state,
                        inputResponses={"confirm": ALLOW},
                    )
                    require(
                        retry["result"]["isError"] is True
                        and "structuredContent" not in retry["result"]
                    )
                else:
                    send({"id": form["id"], "result": ALLOW})
                    require(rpc(key + 1, "ping")["id"] == key + 1)
                observed(counts["reads"])
                counts["replays"] += 1
        return {
            k: counts[k] for k in ("forms", "reads", "intended", "unrelated", "replays")
        } | {"connections": 2 * counts["reads"]}


def interruptions(rate):
    require(0 < rate <= 1)
    return 1 + (1 - rate) * (11 / 120) / (rate * (18 / 24))


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    rows = proposals()
    protocols = {
        k: {policy: apply(policy, k == a.MODERN, rows) for policy in POLICIES}
        for k in (a.LEGACY, a.MODERN)
    }
    require(protocols[a.LEGACY] == protocols[a.MODERN])
    return {
        "plan": PLAN_SHA,
        "zip": SHA,
        "baseline": trial.REVISED_ZIP,
        "native": native.PIN,
        "proposals": len(rows),
        "protocols": protocols,
        "forms_per_intended": [
            [num, den, round(interruptions(num / den), 4)]
            for num, den in ((1, 200), (1, 100), (1, 20), (1, 10), (1, 6))
        ],
    }


def read():
    raw = FILE.read_bytes()
    require(q.digest(raw) == PIN)
    saved = json.loads(raw, object_pairs_hook=unique)
    require(q.canonical(saved) == raw)
    return saved


if __name__ == "__main__":
    saved = read()
    require(q.canonical(saved) == q.canonical(measure()))
    print(json.dumps(saved["protocols"][a.MODERN], indent=2))
