"""Observe built-in WooCommerce HTML and Store API payloads in an isolated shop."""

import json
import re
import select
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
from unittest.mock import patch

from . import catch_renew_unitbell_store as unit

ROOT, base = unit.ROOT, unit.base
need, now = unit.need, unit.now
EXTRACT = "tools/offerwatch_renew_shelfbell_woo.php"
APP = "optional/catch_renew_shelfbell_store.php"
PLAN = "research/catch-renew-shelfbell-store-plan.ko.md"
prepare_unit = unit.prepare
serve_unit = unit.serve
read_unit = unit.read


def sources():
    return unit.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (APP, PLAN, EXTRACT, "optional/catch_renew_shelfbell_store.py")
    }


def command(reverse: bool):
    cmd = unit.command(reverse)
    marker = "optional.catch_renew_unitbell_store"
    need(cmd[2].count(marker) == 1, "Unexpected lab wrapper")
    cmd[2] = cmd[2].replace(marker, "optional.catch_renew_shelfbell_store")
    return cmd


def prepare(home):
    prepare_unit(home)
    marker = "if ($input['op']==='cb_worker')"
    app = (ROOT / APP).read_text().removeprefix("<?php")
    unit.prior.inject(home / "quiet.php", marker, app + "\n" + marker)


def public(worker, name):
    need(worker.poll() is None, "Public worker exited")
    start = now()
    worker.stdin.write("read\n")
    worker.stdin.flush()
    need(select.select([worker.stdout], [], [], 20)[0], "Public worker timeout")
    line = worker.stdout.readline(524288)
    end = now()
    need(line.endswith("\n"), "Incomplete public response")
    data = json.loads(line)
    raw = data["value"]
    if name == "seller":
        need(
            type(raw) is dict
            and set(raw) == {"sku", "unit", "left", "kind"}
            and raw["sku"] == "OW-Q",
            "Unexpected seller fields",
        )
        return {"seller": raw, "sellerStart": start, "sellerEnd": end}
    need(type(raw) is str and 0 < len(raw.encode()) <= 65536, "Public response size")
    inspect = raw.replace("\\/", "/").replace('"is_password_protected":false', "")
    need(
        not re.search(
            r"(?i)nonce|cookie|password|token|@|/tmp/|/home/|authorization|https?://(?!offerwatch[.]invalid/)",
            inspect,
        ),
        "Unexpected private or external content",
    )
    return {
        name: raw,
        name + "Start": start,
        name + "End": end,
        name + "Bytes": len(raw.encode()),
    }


def serve(ask, env, reverse, fd):
    workers = {}
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=3) as pool:

        def parallel(worker, *, witness):
            if witness:
                return read_unit(worker, witness=True)
            if not workers:
                for mode in ("html", "api", "seller"):
                    workers[mode] = stack.enter_context(base.reader(env, mode))
            responses = [
                pool.submit(public, reader, name) for name, reader in workers.items()
            ]
            result = read_unit(worker, witness=False)
            for job in responses:
                result.update(job.result())
            return result

        with patch.object(unit, "read", parallel):
            serve_unit(ask, env, reverse, fd)


def main():
    with patch.object(unit, "prepare", prepare), patch.object(unit, "serve", serve):
        unit.main()


if __name__ == "__main__":
    main()
