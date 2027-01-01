"""Isolated alternative cart schema with at most eight *stored* snapshots."""

import json
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstagain_peaks as peaks

from . import catch_renew_firstagain_live as root

app, reader, seller, runtime = root.app, root.reader, root.seller, root.runtime
now, need, wait = root.now, root.need, root.wait
POLICIES = ("recent", "high", "anchor")
LOW = (95000, 5000)
ONE = (95000, 5001)
CHEAP = (90000, 5000)
TOP = (105000, 5000)
DOWN = [(95000 - i, 5000) for i in range(1, 9)]
# Each control ends with a higher ceiling to separate the next window.
CASES = [
    ("short", [], [ONE], LOW),
    ("gone", [], [ONE, *DOWN], LOW),
    ("flat", [], DOWN, LOW),
    ("decline", [], [ONE, *DOWN], CHEAP),
    ("earlier", [TOP], [ONE, *DOWN], CHEAP),
    ("oldOnly", [TOP], DOWN, CHEAP),
]


def variant(policy):
    need(policy in POLICIES)
    source = seller.PLUGIN.read_text()
    if policy == "recent":
        return source
    changes = [
        ("'offerwatch-firstagain'", "'offerwatch-firstagain-peaks'"),
        ("$r[0] !== $last + 1", "$r[0] <= $last"),
        (
            """    $rows[] = [ $seq, $at, $terms[0], $terms[1], $until ];
    $rows = array_slice( $rows, -8 );""",
            """    $total = $terms[0] + $terms[1];
    $rows = array_values( array_filter( $rows,
        static fn( $r ) => $r[2] + $r[3] > $total
    ) );
    if ( count( $rows ) === 8 ) array_splice( $rows, DROP_INDEX, 1 );
    $rows[] = [ $seq, $at, $terms[0], $terms[1], $until ];""".replace(
                "DROP_INDEX", str(int(policy == "anchor"))
            ),
        ),
    ]
    for a, b in changes:
        need(source.count(a) == 1)
        source = source.replace(a, b)
    return source


def build(folder, policy):
    seller.prepare(folder)
    (folder / "again.php").write_text(variant(policy))
    bridge = folder / "store.php"
    src = bridge.read_text()
    if policy != "recent":
        src = src.replace("'offerwatch-firstagain'", "'offerwatch-firstagain-peaks'")
    tag = "    ow_reply([(int)wc_get_product($id)->get_price()]);"
    need(src.count(tag) == 1)
    bridge.write_text(
        src.replace(
            tag, "    ow_reply(ow_firstagain_publish($id,time()+$input['ttl']));"
        )
    )


def run(ask, policy, folder):
    def api(op, **args):
        return ask("firstinbox", op=op, slot=0, **args)

    def publish(pair, ttl=120):
        t = now()
        doc = api("change", price=pair[0], fee=pair[1], minimum=110000, ttl=ttl)
        saved = now()
        need(doc and doc["rows"][-1][2:4] == list(pair))
        witness = api("fresh")
        need(witness[6] == doc)
        return {
            "begin": t,
            "saved": saved,
            "doc": doc,
            "truth": witness,
            "tested": now(),
        }

    out = {
        "policy": policy,
        "versions": ask("versions"),
        "seed": api("seed", prices=[95000]),
        "runs": [],
    }
    for i, (key, before, hidden, final) in enumerate(CASES):
        print(policy, key, file=sys.stderr, flush=True)
        r = {
            "case": key,
            "preface": [publish(p) for p in before],
            "initial": publish(LOW),
        }
        r["enroll"] = api("return" if i else "prime")
        need(r["enroll"][6] == r["initial"]["doc"])
        prior = r["enroll"][6]["rows"][-1]
        watch = r["watch"] = {
            "shop": "trial",
            "sku": "INBOX-0",
            "limit": 100000,
            "enabled": True,
            "until": now() // 1000 + 180,
        }
        db = folder / (key + ".sqlite")
        if policy == "recent":
            r["register"] = root.client(
                db,
                "register",
                {"watch": watch, "cart": reader.terms(r["enroll"], now())},
            )
        r["missed"] = [publish(p) for p in hidden]
        wait((r["enroll"][2] + 1) * 1000 + 10)
        r["final"] = publish(final, 3)
        stop = r["final"]["doc"]["rows"][-1][4] * 1000
        need(root.screen({"reset": True}) is True)
        r["begin"] = now()
        r["return"] = api("return")
        t = r["end"] = now()
        need(r["return"][6] == r["final"]["doc"])
        quote = reader.terms(r["return"], t)
        if policy == "recent":
            r["client"] = root.client(db, "check", {"cart": quote})
        else:
            quote["extensions"] = {peaks.EXT: r["return"][6]}
            proc = subprocess.run(
                [sys.executable, "-B", "-S", "-m", peaks.__name__, "review"],
                input=json.dumps(
                    {"watch": watch, "previous": prior, "cart": quote}
                ).encode(),
                stdout=subprocess.PIPE,
                timeout=10,
                check=True,
            )
            r["client"] = {
                "start": t,
                "finish": now(),
                "value": json.loads(proc.stdout),
            }
        action = r["client"]["value"]
        if action["action"] == "candidate":
            r["screen"] = root.screen(
                {
                    "mode": policy,
                    "key": "0",
                    "sku": action["sku"] if "sku" in action else watch["sku"],
                    "total": action["total"],
                    "until": action["before_ms"],
                }
            )
        wait(stop)
        r["closing"] = now()
        r["closed"] = publish((99000, 5000))
        out["runs"].append(r)
    out["orders"] = api("end")[0]
    return out


def measure(policy):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        build(folder, policy)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store("UTC", bytecode=True) as ask,
        ):
            return run(ask, policy, folder)


if __name__ == "__main__":
    for policy in POLICIES:
        root.emit({"finished": measure(policy)})
