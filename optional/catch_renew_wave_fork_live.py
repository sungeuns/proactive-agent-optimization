"""Fork after a guarded REST bootstrap, before anonymous session setup."""

import json
import os
import resource
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_finishline_native_live as native
from . import catch_renew_finishline_native_state_live as state
from . import catch_renew_shelfstart_woo_live as shop
from .woo import runtime

HERE = Path(__file__).resolve().parent
ARMS = ("two", "split", "fork")
RULES = ("control", "after-1", "first-1", "after-4", "first-4", "held", "fee", "coast")
ZONE = "04524"


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1e6)


def capture(ask, arm, zone, skus, workers, rule):
    def case(role, **kwargs):
        return ask(role, rule=rule if rule in state.RULES else "control", **kwargs)

    before = cpu()
    if arm in ("split", "two"):
        entry = native.capture(case, arm, zone, skus, workers)
    else:

        def worker(chunk):
            start = time.monotonic_ns()
            result = case("shelf", op="native", skus=chunk, zone=zone, which="fork")
            return [start, time.monotonic_ns(), result]

        start = time.monotonic_ns()
        parts = list(workers.map(worker, (skus[:4], skus[4:])))
        entry = {
            "arm": arm,
            "start": start,
            "parts": parts,
            "stop": time.monotonic_ns(),
        }
    return entry | {"childCpuUs": cpu() - before}


def trial(rep, probe):
    with (
        runtime.store(zone="Asia/Seoul", bytecode=True) as ask,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        doc = {
            "versions": ask("versions"),
            "ids": ask("shelf", op="setup"),
            "scenes": [],
        }
        rules = RULES[::-1] if rep else RULES
        for j, rule in enumerate(rules):
            change = ask(
                "shelf",
                op="change",
                prices=dict.fromkeys(shop.SKUS, 96000),
                rates={"04524": 4000, "63122": 4001},
                out="OW-H" if rule == "held" else None,
                reserve="OW-C" if rule == "held" else None,
                extra="OW-B" if rule == "fee" else "",
            )
            public = ask("shelf", op="public")
            zone = "63122" if rule == "coast" else ZONE
            skus = shop.SKUS[::-1] if rep else shop.SKUS

            def run(a, zone=zone, skus=skus, rule=rule):
                return capture(ask, a, zone, skus, pool, rule)

            if not j:
                doc["warm"] = [run(a) for a in ARMS]
                if probe:
                    break
            shift = RULES.index(rule) % 3
            order = (ARMS[shift:] + ARMS[:shift])[:: -1 if rep else 1]
            results = [run(a) for a in order]
            print(
                rep,
                rule,
                [(e["arm"], round((e["stop"] - e["start"]) / 1e6)) for e in results],
                file=sys.stderr,
                flush=True,
            )
            doc["scenes"].append(
                {"rule": rule, "state": change, "public": public, "arms": results}
            )
        doc["end"] = ask("shelf", op="close")
        return doc


def main(probe):
    shop.need(socket.if_nameindex() == [(1, "lo")] and HERE == Path("/lab/optional"))
    os.umask(0o077)
    root = runtime.HERE
    bootstrap = (root / "bootstrap.php").read_text()
    shelf = native.SHELF.read_text()
    code = native.SOURCE.read_text()
    tag = "if ($role==='store_return')"
    op = "if ($input['op']==='close')"
    uri = "$_SERVER['REQUEST_URI']='/';"
    end = "ow_reply(finishline_trial($input));"
    getter = "$start=$call('GET','cart');"
    shop.need(
        bootstrap.count(tag)
        == bootstrap.count(uri)
        == shelf.count(op)
        == code.count(end)
        == code.count(getter)
        == 1
    )
    bootstrap = bootstrap.replace(
        uri,
        uri
        + "\nif ($role==='shelf' && $input['op']==='native') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/cart';",
    )
    bootstrap = bootstrap.replace(
        "ob_start();",
        """
    if ($role==='shelf' && $input['op']==='native') require __DIR__.'/wave.php';
    $GLOBALS['wave_issued']=0;
    $GLOBALS['wp_filter']['nonce_life'][1][]=['function'=>static function($life,$action) {
        if ($action==='wc_store_api') ++$GLOBALS['wave_issued'];
        return $life;
    },'accepted_args'=>2];
    ob_start();
""",
    )
    fragment = """
        if ($GLOBALS['input']['which']==='fork') {
            $guest=WC()->session->get_customer_id();
            shelf_need(is_string($guest) && $guest!=='');
            $GLOBALS['wave_guest']=hash('sha256',$guest);
        }
"""
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            bootstrap.replace(tag, state.HOOK + shop.HOOK + tag)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(
                op, "if ($input['op']==='native') require __DIR__.'/native.php';\n" + op
            )
        )
        (runtime.HERE / "native.php").write_text(
            code.replace(getter, getter + fragment).replace(end, "wave_finish($input);")
        )
        (runtime.HERE / "wave.php").write_bytes(
            Path(__file__).with_name("catch_renew_wave_fork.php").read_bytes()
        )
        doc = {"runs": [trial(i, probe) for i in range(1 if probe else 2)]}
    print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    shop.need(sys.argv[1:] in (["--probe"], ["--run"]))
    main(sys.argv[1] == "--probe")
