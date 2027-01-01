"""Sift fan-out measurement. Only the completion of local decisions is counted."""

import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_sift as hints

from .catch_renew_sift_live import LOG, api, flash, ms, saves, setup, tls, wait, web

ORDER = ("separate", "shared", "shared", "separate", "mixed", "cancel")
N = 100


def trial(mode, call, port, root):
    def fetch(path):
        sent = ms()
        body = flash.read(port, path)
        page = api.parse(body, path)
        at = ms()
        api.wire.fresh(sent / 1000, page.at, at / 1000)
        assert not page.more
        return [sent, at, len(body), page.at, list(page.items.values())], page

    call(action="terms", ids=[10, 11], sale=None, stock=7)
    registration, catalog = fetch(api.CATALOG)
    states = [root / str(i) for i in range(N)]
    for i, home in enumerate(states):
        with api.dbops.state(home, tls.SITE) as db:
            cap = 99999 if mode == "mixed" and i % 4 == 2 else 100000
            extra = mode == "mixed" and i % 4 == 3
            req = {
                "id": 11 if extra else 10,
                "sku": "CL-02" if extra else "CL-01",
                "budget": cap,
                "hours": 24,
            }
            api.enroll(db, [req], catalog, time.time())
    enrolled = ms()
    start = int(time.time() + 1.2)
    wait(start + 0.01)
    LOG.write_bytes(b"")
    call(action="terms", id=10, sale=95000, start=start, end=start + 3, stock=7)
    cost, raw = saves()[0]
    offer = api.parse(json.dumps(raw).encode(), api.BULLETIN)
    event = hints.event("json", 1, hints.rows(offer))
    matching = []
    for i, home in enumerate(states):
        with api.dbops.state(home, tls.SITE) as db:
            item, sku, cap = db.execute("SELECT id,sku,cap FROM watch").fetchone()
            if hints.match("json", event, 1, {item: (sku, cap)}):
                matching.append(i)
    if mode == "mixed":
        for i in range(1, N, 4):
            with api.dbops.state(states[i], tls.SITE) as db:
                assert api.dbops.remove(db, 10) == 1
    if mode == "cancel":
        call(action="terms", id=10, sale=None)
    ready = ms()

    def confirm(indices):
        read, page = fetch(api.BULLETIN)
        decisions = []
        for i in indices:
            with api.dbops.state(states[i], tls.SITE) as db:
                now = ms()
                found = api.dbops.decide(
                    db, read[0] / 1000, (page.at, page.items), now / 1000
                )
                done = ms()
                decisions.append(
                    [i, now, done, [[v.id, v.sku, v.total, end] for v, end in found]]
                )
        return [read, decisions]

    if mode == "separate":
        with ThreadPoolExecutor(max_workers=6) as pool:
            batches = list(pool.map(confirm, ([i] for i in matching)))
    else:
        batches = [confirm(matching)]
    count = sum(bool(result) for _, rows in batches for _, _, _, result in rows)
    print(mode, len(batches), count, ready - start * 1000, file=sys.stderr, flush=True)
    return {
        "mode": mode,
        "catalog": registration,
        "enrolled": enrolled,
        "start": start,
        "event": event.decode(),
        "saved": cost[0],
        "ready": ready,
        "batches": batches,
    }


def main():
    assert tls.private() and sys.argv[1:] == ["batch"]
    with patch.object(web, "setup", setup), web.store() as (call, site, audit):
        rows = []
        for mode in ORDER:
            with tempfile.TemporaryDirectory() as directory:
                rows.append(trial(mode, call, site["port"], Path(directory)))
        print(
            json.dumps(
                {"versions": call("versions"), "rows": rows, "audit": audit},
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
