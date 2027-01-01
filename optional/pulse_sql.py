"""Separate the SQL cost of startup, one action, and shutdown with Pulse off/on."""

import argparse
import hashlib
import json
import secrets
import statistics
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import pack_woo
from tools.sale_times import require

from . import board_woo as base
from . import url_woo
from .woo import runtime

REPORT = runtime.ROOT / "results/pulse-sql.json"
WIDTHS = (1, 5, 20, 100)
ORDER = ("off", "pulse", "prime", "prime", "pulse", "off")
ROLE = """
if (in_array($role,['pulse_sql','board'],true)) $ow_boot_sql=$wpdb->num_queries;
if ($role==='pulse_sql') {require __DIR__.'/../pulse_sql.php';exit(1);}
if ($role==='pulse_woo') {require __DIR__.'/../pulse_woo.php';exit(1);}
if ($role==='board') {require __DIR__.'/../board_woo.php';exit(1);}
if ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}
"""
# WordPress registers its own shutdown handler earlier, during wp-settings.
CAPTURE = """
    global $wpdb, $ow_boot_sql;
    if (isset($ow_boot_sql)) {
        $before_exit=$wpdb->num_queries;
        register_shutdown_function(static function() use ($before_exit,$data,$ow_boot_sql,$wpdb) {
            if (!did_action('shutdown')) throw new RuntimeException('No WordPress shutdown');
            $data['sql']=['boot'=>$ow_boot_sql,'action'=>$before_exit-$ow_boot_sql,
                          'shutdown'=>$wpdb->num_queries-$before_exit,'total'=>$wpdb->num_queries];
            echo json_encode($data,JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);
        });
        exit(0);
    }
"""


@contextmanager
def shop():
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    for marker, body in [
        ("if ($role==='store_return')", ROLE),
        (
            "$_SERVER['REMOTE_ADDR']='127.0.0.1';",
            url_woo.ENTRY.replace("$role==='url_woo'", "$role==='board'")
            + base.ENTRY
            + "define('OFFERWATCH_PULSE_DIR',$dir.'/private-pulse');\n",
        ),
        ("    echo json_encode($data,", CAPTURE),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    unpack = runtime.unpack
    folder = None

    def install(dest):
        nonlocal folder
        unpack(dest)
        pack_woo._install(dest, pack_woo.DELIVERY_ZIP, pack_woo.DELIVERY_FILES)
        pack_woo._install(dest, pack_woo.PULSE_ZIP, pack_woo.PULSE_FILES)
        folder = dest / "private-pulse"
        folder.mkdir(mode=0o700)

    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(runtime, "unpack", install),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            items = [
                {"sku": f"BOARD-{i:03}", "price": 111000 + i} for i in range(1, 101)
            ]
            mapping = ask("seed", items=items, cost=4000, threshold=100000)["ids"]
            ids = {item["sku"]: mapping[item["sku"]] for item in items}
            require(list(ids.values()) == list(range(10, 110)))
            ask("url_woo", op="style", style="normal")
            approval = ask("board", op="install")
            require(
                approval["hash"] == base.PLUGIN_HASH
                and len(approval["approval"]["items"]) == 100
            )
            ask("url_woo", op="index", ids=ids)
            yield ask, folder / "pulse.json"


def measure():
    with shop() as (ask, file):
        rows = []
        report = {
            "versions": ask("versions"),
            "sha256": hashlib.sha256(pack_woo.pulse_package()).hexdigest(),
            "delivery": base.PLUGIN_HASH,
            "rows": rows,
        }

        def signal():
            if not file.exists():
                return None
            pulse = json.loads(file.read_bytes())
            require(pulse["ids"] == list(range(10, 110)))
            return pulse["tag"]

        def run(action, n):
            before = signal()
            record = {"block": block, "arm": arm, "action": action, "width": n}
            start = time.perf_counter_ns()
            if action == "get":
                mark = secrets.token_hex(16)
                ids = list(range(10, 10 + n))
                reply = ask("board", op="get", uri=base.path("include", ids, mark))
                products = json.loads(reply["body"])
                require(sorted(p["id"] for p in products) == ids)
                for p in products:
                    d = p["extensions"][base.KEY]
                    require(
                        d["check"] == mark
                        and d["total"] == 111000 + p["id"] - 9
                        and d["shipping"] == 0
                    )
                record.update(
                    fingerprint=base.fingerprint(products),
                    body=reply["bytes"],
                    rest=reply["queries"],
                )
            else:
                reply = ask(
                    "pulse_sql",
                    width=n,
                    forward=action == "change",
                    prime=arm == "prime",
                )
                require(
                    reply["saves"] == n
                    if n
                    else reply["fee"] == (3000 if action == "change" else 4000)
                )
            after = signal()
            require((before is not None) == (after is not None) == active)
            record.update(
                sql=reply["sql"],
                tag_changed=before != after,
                wall_us=(time.perf_counter_ns() - start) // 1000,
            )
            return record

        state = False
        for block, arm in enumerate(ORDER):
            active = arm != "off"
            if state != active:
                require(
                    ask("pulse_woo", op="activate" if active else "deactivate")[
                        "active"
                    ]
                    == active
                )
                state = active
            run("get", 100)
            widths = WIDTHS if block % 2 == 0 else WIDTHS[::-1]
            for order in (widths, widths[::-1]):
                for n in order:
                    rows.append(run("get", n))
            for n in (*widths, 0):
                rows.extend([run("change", n), run("reset", n)])
            print(
                block,
                arm,
                [
                    (r["action"], r["width"], r["sql"])
                    for r in rows[-18:]
                    if r["action"] != "reset"
                ],
                flush=True,
            )
        report["orders"] = ask("orders")["count"]
        return report


def grade(data):
    rows = data["rows"]
    require(data["orders"] == 0 and data["delivery"] == base.PLUGIN_HASH)
    require(len(rows) == 18 * len(ORDER))
    for block, arm in enumerate(ORDER):
        sample = rows[block * 18 : (block + 1) * 18]
        widths = WIDTHS if block % 2 == 0 else WIDTHS[::-1]
        expected = [("get", n) for n in (*widths, *widths[::-1])] + [
            (k, n) for n in (*widths, 0) for k in ("change", "reset")
        ]
        require([(r["action"], r["width"]) for r in sample] == expected)
        for r in sample:
            require(r["block"] == block and r["arm"] == arm)
            require(r["tag_changed"] == (arm != "off" and r["action"] != "get"))
            sql = r["sql"]
            require(all(type(v) is int and v >= 0 for v in sql.values()))
            require(sql["total"] == sql["boot"] + sql["action"] + sql["shutdown"])
            if r["action"] == "get":
                require(sql["action"] == r["rest"])
    summary = {}
    for test in ("get", "save"):
        totals = {}
        for n in WIDTHS if test == "get" else (0, *WIDTHS):
            group = [
                r
                for r in rows
                if r["width"] == n and (r["action"] == "get") == (test == "get")
            ]
            if test == "get":
                require(
                    len({(r["fingerprint"], r["body"], r["rest"]) for r in group}) == 1
                )
            output = {}
            for arm in ("off", "pulse", "prime"):
                trial = [r for r in group if r["arm"] == arm]
                require(len(trial) == 4)
                output[arm] = statistics.median_low(r["sql"]["total"] for r in trial)
                require(all(r["sql"] == trial[0]["sql"] for r in trial))
            require(len({r["sql"]["action"] for r in group}) == 1)
            totals[str(n)] = output
        summary[test] = totals
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    fresh = cli.parse_args().measure
    result = measure() if fresh else json.loads(REPORT.read_bytes())
    print(grade(result))
    if fresh:
        REPORT.write_text(json.dumps(result, indent=2) + "\n")
