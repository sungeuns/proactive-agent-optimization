"""Precompute only a local font list. Never send a calibration message to test devices."""

import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_mirror_cases as plan
from . import catch_renew_mirror_cold_live as cold
from . import catch_renew_mirror_live as live
from . import catch_renew_reprice_live as store
from .catch_renew_reprice_live import NS, nd, need


def round_one(ctx, pool, n, templates):
    setup = []
    original = nd.child

    def launch(args, env):
        if Path(args[0]).name == "dunst":
            fmt, method = plan.order(len(setup), n, False)
            warm = (plan.METHODS.index(method) + plan.FORMATS.index(fmt) + n // 2) % 2
            cache = Path(env["HOME"]) / ".cache/fontconfig"
            need(not cache.exists())
            if warm:
                start = NS()
                subprocess.run(
                    ["/usr/bin/fc-list"],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    check=True,
                    timeout=12,
                )
                size = sum(f.stat().st_size for f in cache.glob("*") if f.is_file())
                need(size > 0)
                setup.append([start, NS(), size])
            else:
                setup.append(None)
        return original(args, env)

    with ExitStack() as stack:
        with patch.object(nd, "child", launch):
            screens = [stack.enter_context(nd.desktop()) for _ in range(10)]
        need(len(setup) == 10)
        for screen in screens:
            screen.templates = templates
            need(screen.state() == "blank")
        run = live.run(ctx, screens, pool, "RP-03", "normal", n, False)
        run["setup"] = setup
        return run


if __name__ == "__main__":
    with (
        patch.object(cold, "round_one", round_one),
        patch.object(store, "study", cold.study),
    ):
        store.main("first")
