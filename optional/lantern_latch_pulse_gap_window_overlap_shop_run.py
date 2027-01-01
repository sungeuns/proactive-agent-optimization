"""Opt-in synthetic guest carts, shared Trail and five isolated virtual displays."""

import io
import json
import re
import subprocess
import sys
import zipfile
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_mcp as merchant
from tools import lantern_latch_pulse_gap_window_overlap_watch as watch
from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_agent as kit
from . import lantern_latch_pulse_gap_window_overlap_shop_gate as gate
from . import lantern_latch_pulse_gap_window_recheck_shop_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec, SKUS = lab.base, lab.old, lab.rec, lab.SKUS
SKU, CAP, SERIES = SKUS[0], 100000, "Coast"
STEM = kit.STEM + "-shop"
FILE = kit.FILE.with_name(STEM + ".json")
SCRIPT = kit.SCRIPT.with_name(STEM.replace("-", "_") + ".cjs")
PLAN = "research/" + STEM + "-plan.ko.md"
PLAN_SHA = "d95a722e0030122198c9c711d468380e669e6ecb47dfd26f7dc965876149380d"
ARMS = ("current_html", "current_json", "high_json", "trail_html", "trail_mcp")
LOW, HIGH = (99000, 99000), (120000, 99000)
CASES = (
    ("steady", LOW),
    ("lower", (101000, 99000)),
    ("edge", (100000, 99000)),
    ("middle", (110000, 99000)),
    ("peer", (99000, 120000)),
    ("tie", HIGH),
    *(
        (fault, (101000, 99000))
        for fault in ("cheaper", "shipping", "stock", "withdrawn", "stale", "late")
    ),
)


def php(shipping=False):
    """Confine temporary changes to the fixture's allowlist, sale duration and fee."""
    raw = lab.prior.lab.lab.php()
    changes = [
        (
            b"'99000','98000','102000'",
            b"'99000','98000','102000','100000','101000','110000','120000'",
        )
    ]
    if shipping:
        # Keep the unit price fixed, and modify only the flat-rate setting and assertion.
        changes.extend(
            [
                (b"'cost'=>'4000'", b"'cost'=>'6000'"),
                (b"['price'] === '4000'", b"['price'] === '6000'"),
            ]
        )
    for old_text, replacement in changes:
        need(raw.count(old_text) == 1)
        raw = raw.replace(old_text, replacement)
    return raw


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return lab.sources() | {
        PLAN: PLAN_SHA,
        "kit": kit.read()["kit"],
        "client": kit.REVISION,
        "trial_php": digest(php()),
        "shipping_php": digest(php(True)),
        **{
            str(p.relative_to(ROOT)): digest(p.read_bytes())
            for p in (
                SCRIPT,
                SCRIPT.with_name(SCRIPT.stem + "_gate.py"),
                SCRIPT.with_name(SCRIPT.stem + "_run.py"),
                kit.PUBLISHER,
            )
        },
    }


def packet_html(doc):
    title, series, times, rows = doc
    out = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>매장 가격표</title>',
        f"<h1>{series} {title}</h1>",
        "<h2>관측 초</h2><ol>",
    ]
    out.extend(f"<li>{t}</li>" for t in times)
    out.extend(
        [
            "</ol><h2>유효한 고점과 현재가</h2>",
            "<table><tr><th>상품</th><th>관측 초</th><th>배송 포함 원</th></tr>",
        ]
    )
    for key, points in rows:
        for i, amount in points:
            out.append(f"<tr><td>{key}</td><td>{times[i]}</td><td>{amount:,}</td></tr>")
    return "\n".join([*out, "</table></html>"])


def unpack(body):
    """Only the public Korean table layout used here, with canonical round trip."""
    need(type(body) is str and 0 < len(body) <= 10000)
    times = [int(x) for x in re.findall(r"<li>([0-9]+)</li>", body)]
    rows = {}
    for key, t, price in re.findall(
        r"<tr><td>(SKU[0-9]+)</td><td>([0-9]+)</td><td>([0-9,]+)</td></tr>", body
    ):
        rows.setdefault(key, []).append(
            [times.index(int(t)), int(price.replace(",", ""))]
        )
    doc = ["OfferWatch-Trail-1", SERIES, times, [[k, v] for k, v in rows.items()]]
    raw = watch.encode(doc)
    need(
        merchant.parse(raw) == doc
        and list(rows) == list(SKUS)
        and packet_html(doc) == body
    )
    return raw


def publish(folder, tables):
    times = [t for t, _ in tables]
    series = [[k, [b[k] for t, b in tables]] for k in SKUS]
    response = json.loads(
        subprocess.check_output(
            ["node", str(SCRIPT), str(folder / "seller")],
            input=canonical([SERIES, times, series]),
            cwd=ROOT,
            timeout=10,
        ),
        object_pairs_hook=unique,
    )
    text = response["body"]
    doc = merchant.parse(text.encode())
    # Generate the same visible information, without any hidden JSON in the table.
    html = packet_html(doc)
    result = {arm: base.paths.encode(arm, tables[-1][1]).decode() for arm in ARMS[:2]}
    highest = {
        k: [
            values[-1],
            *max((price, t) for price, t in zip(values, times, strict=True)),
        ]
        for k, values in series
    }
    result.update(
        high_json=watch.encode(highest).decode(), trail_html=html, trail_mcp=text
    )
    return {
        "body": result,
        "protocol": response["protocol"],
        "params": response["params"],
    }


def run_cli(device, arm, op, t, raw=None):
    args = [sys.executable, "-I", "-B", "-S", "watch.py", op, arm + ".db"]
    if op == "init":
        args.append("config.json")
    now = old.now() // 1000
    got = json.loads(
        subprocess.check_output(
            [*args, str(t), str(now)], cwd=device, input=raw or b"", timeout=5
        ),
        object_pairs_hook=unique,
    )
    return [now, got]


def local(arm, body, t, previous, device):
    if arm.startswith("trail"):
        raw = unpack(body) if arm == "trail_html" else body.encode()
        first = previous is None
        logs = [run_cli(device, arm, "init" if first else "sync", t, raw)]
        if not first:
            for _ in range(2):
                logs.append(run_cli(device, arm, "take", t))
                logs.append(run_cli(device, arm, "sync", t, raw))
            need(logs[3][1] == watch.view("empty"))
        receipt = None if first else logs[1][1]
        return {
            "log": logs,
            "ticket": receipt if receipt and receipt["status"] == "review" else None,
        }
    if arm == "high_json":
        current, peak, when = json.loads(body, object_pairs_hook=unique)[SKU]
    else:
        current = base.paths.decode(arm, body.encode())[SKU]
        peak, when = current, t
    ticket = None
    if previous is not None:
        cursor, last = previous
        need(cursor < t)
        over = when if peak > CAP and when >= cursor else cursor if last > CAP else None
        if over is not None and current <= CAP:
            ticket = watch.view("review", observed=t, total=current, over_at=over)
    return {"receipt": [t, current], "ticket": ticket}


def visit(folder, tables, order, state):
    at = tables[-1][0]
    call = rec(publish, folder, tables)
    logs = {}
    for arm in order:
        body = call[1]["body"][arm]
        logs[arm] = rec(local, arm, body, at, state.get(arm), folder / "agent")
        state[arm] = logs[arm][1].get("receipt", True)
    return {"public": call, "readers": logs}


def decide(name, view, edit, site, workers, devices, special):
    if name in ("stock", "shipping", "cheaper"):
        mode = "stock" if name == "stock" else "new"
        amounts = (98000, 99000) if name == "cheaper" else LOW
        with patch.object(base, "PHP", special if name == "shipping" else base.PHP):
            view["change"] = rec(base.call, site, "edit", mode, *amounts, *base.NORMAL)
            view["carts"] = base.quotes(site, workers)
    else:
        if name == "late":
            old.until(edit["until"] - 3500)
        view["carts"] = base.quotes(site, workers)
    quote = view["carts"][SKU][1]
    if name == "stale":
        old.until(quote["at"] + 1610)
    now = view["issued"] = old.now()
    view["firm"] = min(now + 5000, edit["until"])
    consent = view["consent"] = name != "withdrawn"
    decisions = view["decisions"] = {}
    for arm, (_, screen, _) in devices.items():
        ticket = view["readers"][arm][1]["ticket"]
        start = old.now()
        status = gate.check(
            ticket,
            quote,
            sku=SKU,
            cap=CAP,
            observed=edit["at"] // 1000,
            sale=edit["until"],
            firm=view["firm"],
            now=start,
            consent=consent,
        )
        log = decisions[arm] = {"at": start, "status": status}
        if status == "ready":
            key = old.panel(((SKU, ticket["total"]),))
            need(key in old.PANELS)
            log.update(key=key, send=rec(screen.send, key, timeout=3500))
    # One controlled seller writer. Do not change any price during the commitment.
    old.until(max(view["firm"] + 10, old.now() + 850))


def trial(root, site, workers, screens, index, name, hidden):
    folder = root / str(index)
    with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
        z.extractall(folder)
    phpfile, special = site.dir / "trail.php", site.dir / "fee.php"
    if not index:
        phpfile.write_bytes(php())
        special.write_bytes(php(True))
    n = len(ARMS)
    offset = index % n
    order = ARMS[offset:] + ARMS[:offset]
    row = {"case": name, "order": order, "screens": {}, "steps": []}
    devices = {}
    for arm in order:
        k = (index + ARMS.index(arm)) % n
        devices[arm] = (None, screens[k], k)
        row["screens"][arm] = {"screen": k, "samples": []}
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        devices,
        {k: v["samples"] for k, v in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        tables, state = [], {}
        with patch.object(base, "PHP", phpfile):
            for i, amounts in enumerate((LOW, LOW, HIGH, LOW, hidden, LOW)):
                old.until((old.now() // 1000 + 1) * 1000 + 10)
                change = rec(base.call, site, "edit", "new", *amounts, *base.NORMAL)
                carts = base.quotes(site, workers)
                edit = change[1]
                step = {"edit": change, "carts": carts}
                row["steps"].append(step)
                board = lab.prior.lab.source.live.checked(edit, carts)[1]
                tables.append((edit["at"] // 1000, board))
                if i == 1:
                    config = {
                        "sku": SKU,
                        "cap": CAP,
                        "series": SERIES,
                        "stop": tables[-1][0] + 120,
                    }
                    (folder / "agent/config.json").write_bytes(watch.encode(config))
                    row["config"] = config
                if i in (1, 2, 3, 5):
                    step["visit"] = visit(folder, tables, order, state)
                if i in (3, 5):
                    decide(
                        name if i == 5 else "ordinary",
                        step["visit"],
                        edit,
                        site,
                        workers,
                        devices,
                        special,
                    )
                if i != 5:
                    need(old.now() < edit["until"])
            row["rise"] = rec(base.call, site, "edit", "new", *HIGH, *base.NORMAL)
            row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [
            [row["steps"][i]["visit"]["decisions"][k]["status"] for k in ARMS]
            for i in (3, 5)
        ],
        flush=True,
    )
    return row


def measure():
    from functools import partial
    from pathlib import Path

    package = (
        ROOT / "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json"
    )
    need(json.loads(package.read_bytes())["version"] == kit.REVISION)
    # Avoid a second bootstrap-only bytecode cache on the limited /tmp volume.
    runtime = old.lab.shop.rt
    bootstrap = runtime.store

    def uncached(*args, **kwargs):
        return bootstrap(*args, **(kwargs | {"bytecode": False}))

    with (
        patch.object(runtime, "store", uncached),
        TemporaryDirectory() as tmp,
        patch.multiple(
            base,
            ARMS=ARMS,
            CASES=CASES,
            sources=sources,
            run_case=partial(trial, Path(tmp)),
        ),
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
