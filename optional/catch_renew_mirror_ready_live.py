"""Repeat the unchanged main study after preparing fonts on each test desktop."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_mirror_cases as plan
from . import catch_renew_mirror_live as live
from . import catch_renew_reprice_live as store
from .catch_renew_reprice_live import NS, nd, need


def run(mode):
    original = nd.child
    study = store.study
    prepared = []

    def launch(args, env):
        if Path(args[0]).name == "dunst":
            cache = Path(env["HOME"]) / ".cache/fontconfig"
            need(not cache.exists())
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
            prepared.append([start, NS(), size])
        return original(args, env)

    def collect(root, mode):
        data = study(root, mode)
        need(len(prepared) == 10)
        return data | {"fontSetup": prepared}

    with (
        patch.object(nd, "child", launch),
        patch.object(store, "run", live.run),
        patch.object(store, "study", collect),
        patch.object(store, "TESTS", plan.TESTS),
    ):
        store.main(mode)


if __name__ == "__main__":
    run(sys.argv[1])
