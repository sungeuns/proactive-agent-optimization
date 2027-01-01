"""Fresh local publisher, new MCP pipe and new private reader at every reconnect."""

import gzip
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_lotkeep as keep
from tools import offerwatch_renew_lotkeep_mcp as pipe

from . import catch_renew_lotbell_capture as lab
from . import catch_renew_lotkeep_kit as kit
from .catch_renew_cartbell_capture import ROOT, launch, need, now, old, read, wait

MODES = ("probe", "first", "repeat")
A = ("open", 0, 96000)
HIGH = ("open", 0, 97000)
B = ("even", 0, 96000)
C = ("cap3", 0, 96000)
FOREIGN = ("other", 0, 96000)
CASES = (
    ("rule", A, B, A),
    ("otherPair", A, C, A),
    ("release", A, ("open", 3, 96000), A),
    ("pool", A, ("open", 2, 96000), A),
    ("ordinary", A, A, A),
    ("price", HIGH, HIGH, A),
    ("priceGap", A, HIGH, A),
    ("foreign", A, FOREIGN, A),
    ("blocked", A, C, B),
    ("known", B, B, A),
    ("over", A, B, HIGH),
    ("still", C, A, ("triple", 0, 96000)),
)
WAITS = (0, 360, 850)
FILES = (
    "optional/catch_renew_lotkeep_capture.py",
    "research/catch-renew-lotkeep-plan.ko.md",
)
MARKET = kit.SCOPE


def sources():
    return (
        lab.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}
        | {"LotKeep.pyz": old.lab.digest(kit.app())}
    )


def plan(mode):
    need(mode in MODES)
    pairs = [(c, d) for d in WAITS for c in CASES]
    if mode == "probe":
        pairs = [pairs[i] for i in (0, 1, 7, 14, 33)]
    out = []
    for (name, a, b, c), delay in pairs[::-1] if lab.reverse(mode) else pairs:
        for i, (rule, hold, price) in enumerate((a, b, c, HIGH)):
            step = [name, delay, 1240 if i == 3 else 0]
            pool = "shared" if name == "pool" else "separate"
            out.append(
                (step, lab.prior.scenario(pool, 4, (rule, hold, 0), price, ((2, 1),)))
            )
    return out


def cli(app, op, target, *args, data=None):
    cmd = [sys.executable, "-I", "-B", "-S", str(app), op, str(target), *args]
    response = subprocess.run(
        cmd,
        input=keep.encode(data) if data is not None else b"",
        capture_output=True,
        check=False,
        timeout=8,
        env={},
    )
    need(response.returncode == 0 and not response.stderr)
    return keep.sync.lot.base.parse(response.stdout)


def display(folder):
    cmd = lab.sandbox(folder)
    cmd[cmd.index("--chdir") + 1] = "/lab"
    need(cmd[-3] == "--")
    return cmd[:-2] + [
        "/usr/bin/python3",
        "-B",
        "-m",
        "optional.catch_renew_cartbell_screen",
    ]


def send(p, obj):
    p.stdin.write(keep.encode(obj) + b"\n")
    p.stdin.flush()


def eligibility(r):
    ok, total = lab.prior.prior.options(r, "html", (2, 1))
    return ok and total <= 292000


def compare(initial, current):
    test = keep.sync.Watch("shop", list(lab.SKUS), 2, 1, 4000, 292000)
    for message in (initial, current):
        frame = message["wire"]["current"]
        result = test.step(frame["observed"], frame)
    gap = current["wire"]["current"]["seq"] - initial["wire"]["current"]["seq"]
    direct = result["action"] == "display"
    guessed = direct or (result["verdict"] == "possible" and gap >= 2)
    changed = current["reading"]["changed"]
    return [
        not eligibility(initial["store"]) and eligibility(current["store"]),
        direct,
        guessed,
        bool(changed),
    ]


def setup(folder):
    app = folder / "LotKeep.pyz"
    app.write_bytes(kit.app())
    return app


def run(mode, shop, screen, folder):
    app = setup(folder)
    start = now()
    send(screen, start)
    rows = []
    lanes = [1, 2, 3, 4]
    if lab.reverse(mode):
        lanes.reverse()
    for j, (step, req) in enumerate(plan(mode)):
        i = j % 4
        if i == 0:
            merchant, device = folder / f"s{j}.db", folder / f"w{j}.db"
            cli(app, "new-seller", merchant, "shop", "OW-Q", "OW-S", "local1")
            cli(app, "new-reader", device, "local1", "0", data=kit.CONFIG)
        if step[2]:
            wait(rows[-1]["store"]["after"] + step[2] * 1000)
        row = {"request": req, "step": step, "ask": now()}
        send(shop, req)
        r = row["store"] = read(shop)
        row["received"] = now()
        seller = cli(
            app,
            "seller",
            merchant,
            data={"local": r["seller"], "observed": r["after"] // 1000},
        )
        row["committed"] = now()
        row["seller"] = seller
        if i != 1:
            if i == 2:
                wait(r["after"] + step[1] * 1000)
            row["reconnect"] = now()
            with pipe.server(app, merchant, MARKET) as conn:
                row["wire"] = conn.read(MARKET)
                row["bytes"] = conn.traffic
            row["got"] = now()
            row["reading"] = cli(
                app,
                "reader",
                device,
                data={"packet": row["wire"], "cancel": [], "now": row["got"] // 1000},
            )
            row["returned"] = now()
        if i == 2:
            row["decisions"] = compare(rows[-2], row)
            for k in lanes:
                if row["decisions"][k - 1]:
                    send(screen, [k, 292000, j, now()])
            row["againAt"] = now()
            row["again"] = cli(
                app,
                "reader",
                device,
                data={
                    "packet": row["wire"],
                    "cancel": [],
                    "now": row["againAt"] // 1000,
                },
            )
            row["againDone"] = now()
        if i == 3:
            for k in lanes:
                if rows[-1]["decisions"][k - 1]:
                    send(screen, ["close", k, j - 1, now()])
            time.sleep(0.22)
        rows.append(row)
        if (j + 1) % 24 == 0:
            print(
                mode, j + 1, "observations", round((now() - start) / 1e6, 1), flush=True
            )
    send(screen, ["end"])
    samples = read(screen)
    send(screen, 0)
    return rows, {"start": start, "end": now(), **samples}


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-lotkeep-{mode}.json.gz"


def measure(mode):
    before = sources()
    with ExitStack() as ctx:
        folder = Path(
            ctx.enter_context(tempfile.TemporaryDirectory(dir=ROOT / "artifacts"))
        ).resolve()
        screen = ctx.enter_context(launch(display(folder), {}))
        shop = ctx.enter_context(
            launch(lab.store.command(lab.reverse(mode)), {"PATH": "/usr/bin:/bin"})
        )
        setup_info = read(shop)
        templates = read(screen)
        rows, samples = run(mode, shop, screen, folder)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = read(shop)
    old.exact(before, sources())
    return {
        "mode": mode,
        "setup": setup_info,
        "sources": before,
        "templates": templates,
        "rows": rows,
        "trial": {"stream": samples},
        "close": close,
    }


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        target = path(mode)
        need(not target.exists())
        doc = measure(mode)
        print(len(doc["trial"]["stream"]["frames"]), "frames")
        if mode == "probe":
            print([r.get("decisions") for r in doc["rows"] if "decisions" in r])
        else:
            raw = gzip.compress(old.lab.canonical(doc), mtime=0)
            with target.open("xb") as f:
                f.write(raw)
            print(mode, old.lab.digest(raw))
