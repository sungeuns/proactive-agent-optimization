"""Independently read seller projections, public documents and complete guest carts."""

import gzip
import sys
import tempfile
import time
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_lotbell as lot

from . import catch_renew_lotbell_store as store
from . import catch_renew_rulebell_capture as prior
from .catch_renew_cartbell_capture import ROOT, need, old

MODES, CHANNELS, BOTH, SKUS, POOLS = (
    prior.MODES,
    prior.CHANNELS,
    prior.BOTH,
    prior.SKUS,
    prior.POOLS,
)
reverse, active = prior.reverse, prior.active
RULES = ("open", "cap3", "min3", "even", "triple", "four", "each2", "each1", "other")
FILES = (
    "tools/offerwatch_renew_lotbell.py",
    "research/catch-renew-lotbell-plan.ko.md",
    "optional/catch_renew_lotbell_capture.py",
)
PROFILES = tuple(
    (a + "-" + b, a, b, (0, 50, 85, 120)[(i + j) % 4], 760)
    for i, a in enumerate(RULES[:-1])
    for j, b in enumerate(RULES[:-1])
) + (
    ("recoverUnknown", "other", "open", 65, 760),
    ("foreign", "other", "other", 65, 760),
    ("brief", "triple", "even", 120, 320),
    ("briefOpen", "open", "four", 65, 320),
)


def plan(mode):
    need(mode in MODES)
    if not active(mode):
        cases = [
            (["grid", 0, 0], prior.scenario(pool, n, (rule, a, b)))
            for n in (4, 3, 2, 1)
            for pool in POOLS
            for a, b in product(range(n + 1), repeat=2)
            if pool != "shared" or a + b <= n
            for rule in RULES
        ]
        return cases[::-1] if reverse(mode) else cases
    scenes = (
        PROFILES
        if mode != "probe"
        else (PROFILES[24], PROFILES[3], PROFILES[-4], PROFILES[-1])
    )
    out = []
    for name, before, after, lag, dwell in scenes[::-1] if reverse(mode) else scenes:
        for rule, unit, delay, wait in (
            ("open", 97000, lag, 0),
            (before, 96000, lag, 0),
            (after, 96000, lag, dwell),
            ("open", 97000, lag, 840),
            ("open", 97000, 0, 315),
        ):
            out.append(
                (
                    [name, delay, wait],
                    prior.scenario("separate", 4, (rule, 0, 0), unit, ((2, 1),)),
                )
            )
    return out


def programs():
    files = prior.programs()
    for name in ("host.cjs", "screen.py"):
        s = files[name].decode().replace("388000", "292000").replace("388001", "292001")
        s = (
            s.replace("qty:4", "qty:3")
            .replace("offer.qty,4", "offer.qty,3")
            .replace("각 2개", "2개 + 1개")
        )
        files[name] = (
            s.replace("rule-flat", "lot-flat")
            .replace("180000", "300000")
            .replace("150000000", "270000000")
            .encode()
        )
    return files


def sources():
    return (
        prior.sources()
        | store.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}
        | {"lot-" + k: old.lab.digest(v) for k, v in programs().items()}
    )


def sandbox(folder):
    cmd = prior.sandbox(folder)
    for name, buf in programs().items():
        (folder / name).write_bytes(buf)
    return cmd


def local(r, key):
    if key == "seller":
        raw = old.lab.canonical(lot.publish(r["seller"], list(SKUS)))
        menu = lot.base.parse(raw)
        result = lot.choose(menu, list(SKUS), 2, 1, 4000, 292000)
        ok, total = result["enough"], result["total"]
    elif key == "joint":
        total = r["carts"][0]["cart"]
        ok = total is not None
    else:
        need(key in ("html", "api"))
        ok, total = prior.prior.options(r, key, (2, 1))
    if ok is None:
        return ["unknown", None, None, None]
    if not ok:
        return ["limit", None, None, 0]
    need(total in (292000, 295000))
    return ["count", (total - 4000) // 3, 4000, 3]


def run(shop, agent, mode, market):
    with patch.multiple(prior, plan=plan, local=local):
        return prior.run(shop, agent, mode, market)


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-lotbell-{mode}.json.gz"


def measure(mode):
    before = sources()
    with ExitStack() as ctx:
        shop = ctx.enter_context(
            prior.launch(store.command(reverse(mode)), {"PATH": "/usr/bin:/bin"})
        )
        agent = market = None
        if active(mode):
            folder = Path(
                ctx.enter_context(tempfile.TemporaryDirectory(dir=ROOT / "artifacts"))
            )
            agent = ctx.enter_context(prior.launch([*sandbox(folder), mode], {}))
        setup = prior.trial.read(shop)
        need(setup["ready"])
        if agent:
            market = prior.trial.read(agent)["ready"]
        rows = run(shop, agent, mode, market)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = prior.trial.read(shop)
        result = None
        if agent:
            time.sleep(0.36)
            agent.stdin.close()
            result = prior.trial.read(agent)
    old.exact(before, sources())
    return {
        "sources": before,
        "mode": mode,
        "market": market,
        "rows": rows,
        "trial": result,
        "setup": setup,
        "close": close,
    }


if __name__ == "__main__":
    for label in sys.argv[1:]:
        target = path(label)
        need(not target.exists())
        doc = measure(label)
        if active(label):
            print(label, doc["trial"]["stream"]["stats"], flush=True)
        if label != "probe":
            buf = gzip.compress(old.lab.canonical(doc), mtime=0)
            with target.open("xb") as f:
                f.write(buf)
            print(label, old.lab.digest(buf), flush=True)
