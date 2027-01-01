"""Follow-up: the first real notification on every new local desktop."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import patch

from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_mirror_cases as plan
from . import catch_renew_mirror_http as http
from . import catch_renew_mirror_live as live
from . import catch_renew_reprice_live as store
from .catch_renew_reprice_live import lab, nd, need, stamp


def round_one(ctx, pool, n, templates):
    sent = {}
    expiry = None
    publish = http.Host.publish

    def record(host, sku, price, until):
        nonlocal expiry
        if until:
            expiry = until
        return publish(host, sku, price, until)

    def wrap(i, screen):
        fmt, method = plan.order(i, n, False)
        adaptive = (plan.METHODS.index(method) + plan.FORMATS.index(fmt) + n) % 2
        original = screen.send

        def send(key, timeout):
            now = stamp()
            ms = duration(expiry, now) if adaptive else timeout
            need(timeout == 1190 and ms and i not in sent)
            sent[i] = [now, ms]
            return original(key, ms)

        screen.send = send
        screen.templates = templates
        need(screen.state() == "blank")
        return screen

    with ExitStack() as stack, patch.object(http.Host, "publish", record):
        screens = [wrap(i, stack.enter_context(nd.desktop())) for i in range(10)]
        run = live.run(ctx, screens, pool, "RP-03", "normal", n, False)
        run["timeouts"] = [sent.get(i) for i in range(10)]
        return run


def study(root, mode):
    with lab.service(root) as ctx, ThreadPoolExecutor(max_workers=10) as pool:
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])
        with nd.desktop() as calibration:
            meta.update(store.capture([calibration]))
        meta["runs"] = [round_one(ctx, pool, n, meta["templates"]) for n in range(4)]
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


if __name__ == "__main__":
    with patch.object(store, "study", study):
        store.main("first")
