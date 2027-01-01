"""Observe a disposable merchant forty times, then wake a private local device."""

import io
import json
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_local as local

from . import lantern_latch_pulse_kit as kit
from . import lantern_latch_pulse_time_run as old
from . import lantern_latch_pulse_woo_lab as w
from .lantern_latch_pulse_time_run import (
    CAPS,
    COUNT,
    PANELS,
    ROOT,
    SERIES,
    SKUS,
    base,
    command,
    lab,
    need,
    now,
    panel,
    prev,
    prior,
    recorded,
    shop,
    sprint,
    until,
)

TOTALS = ([99000, 98000], [102000, 102000], [99000, 98000])
TICKS = 40
PHP = "tools/lantern_latch_pulse_woo.php"
EXTEND = """
if (wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || get_current_user_id() || WP_HOME !== 'http://offerwatch.invalid'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock'
    || ABSPATH !== getenv('OW_LAB').'/wordpress/' || OFFERWATCH_CHANGES['until'] <= time()) exit(2);
add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
$u = get_user_by('login', 'lead-manager');
if (!$u || !user_can($u, 'manage_woocommerce')) exit(2);
wp_set_current_user($u->ID);
$end = time()+180;
foreach (OFFERWATCH_CHANGES['items'] as $id=>$sku) {
    $item = wc_get_product($id);
    if (!$item instanceof WC_Product_Simple || $item->get_sku() !== $sku) exit(2);
    $item->set_date_on_sale_to($end);
    if ($item->save() !== $id) exit(2);
    $item = wc_get_product($id);
    if ($item->get_date_on_sale_to()->getTimestamp() !== $end) exit(2);
    $totals[$sku] = (int)$item->get_price() + 4000;
}
echo json_encode(['at'=>(int)floor(microtime(true)*1000), 'until'=>$end*1000,
    'totals'=>[$totals['SKU0000'],$totals['SKU0001']]], JSON_THROW_ON_ERROR);
"""


def sources():
    return old.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "tools/lantern_latch_pulse_local.py",
            "tools/lantern_latch_pulse_local_demo.py",
            "tools/lantern_latch_pulse_cli.py",
            PHP,
            "optional/lantern_latch_pulse_woo_lab.py",
            "optional/lantern_latch_pulse_woo_run.py",
            "research/lantern-latch-pulse-woo-plan.ko.md",
        )
    }


def edit(site, i):
    r = shop.edit(site, TOTALS[i], (30, 30))
    if i < 2:
        return {"at": r["at"], "until": r["until"][SKUS[0]], "totals": TOTALS[i]}
    w._check(site)
    raw = site.run(
        w.wp.PHAR, "--skip-packages", "--no-color", "eval", EXTEND, guest=True
    )
    doc = json.loads(raw)
    need(doc["totals"] == TOTALS[i])
    return doc


def normal(path, raw):
    p.publish(path, SERIES, raw)
    return p.fetch(path, 0)["head"][0]


def display(site, screen, device, source):
    rec = {"carts": {}, "notify": [], "samples": []}

    def emit(items, limit):
        key = panel(items)
        need(key in PANELS and now() < limit)
        ident = screen.send(key, timeout=570)
        rec["notify"].append({"key": key, "id": ident, "at": now()})
        return True

    def carts(keys):
        need(not rec["carts"])
        tasks = {k: pool.submit(recorded, shop.quote, site, k) for k in keys}
        rec["carts"] = {k: t.result() for k, t in tasks.items()}
        return {k: r[1] for k, r in rec["carts"].items()}

    def visit():
        return local.visit(
            device, source, SERIES, allowed=lambda: True, carts=carts, emit=emit
        )

    with ThreadPoolExecutor(4) as pool:
        started, done = Event(), Event()
        task = pool.submit(
            prior.monitor,
            {"one": (device, screen, 0)},
            {"one": rec["samples"]},
            started,
            done,
        )
        try:
            need(started.wait(2))
            rec["first"] = recorded(visit)
            time.sleep(0.110)
            rec["retry"] = recorded(visit)
            time.sleep(0.82)
        finally:
            done.set()
            task.result(timeout=3)
    need(screen.state() == "blank")
    return rec


def exercise(site, screen, data):
    folder = site.dir / "kit"
    folder.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
        z.extractall(folder)
    for name in [PHP] + [f"tools/{key}.py" for key in kit.LIB]:
        need((folder / name).read_bytes() == (ROOT / name).read_bytes())
    (folder / "caps.json").write_bytes(p.encode(CAPS))
    standard = site.dir / "normal.db"

    def cli(*args, raw=b""):
        task = subprocess.run(
            [sys.executable, "-I", "-B", ".", *args],
            cwd=folder,
            check=False,
            input=raw,
            capture_output=True,
            timeout=6,
        )
        if task.returncode or task.stderr:
            raise ValueError(task.stderr[:350])
        return json.loads(task.stdout)

    rows = data["rows"] = []
    for i in range(TICKS):
        if i:
            until(rows[-1]["capture"][1]["observed"] + 1010)
        row = {}
        if i < len(TOTALS):
            row["edit"] = recorded(edit, site, i)
            if i == 0:
                data["approved_until"] = w.grant(site, SKUS)["until"]
        row["export"] = recorded(lambda: w.export(site, folder / PHP).decode("ascii"))
        raw = row["export"][1].encode("ascii")
        row["capture"] = recorded(
            lambda raw=raw: cli("capture", "source.db", SERIES, raw=raw)
        )
        row["normal"] = recorded(normal, standard, raw)
        if i == 0:
            data["enroll"] = recorded(
                cli, "start", "watch.db", "source.db", SERIES, "caps.json"
            )
        rows.append(row)
        if i < 3 or not (i + 1) % 10:
            print(i + 1, row["capture"][1], flush=True)
    try:
        p.fetch(standard, 1)
    except ValueError:
        data["window"] = {
            "after": 1,
            "through": rows[-1]["normal"][1],
            "retained": len(p.fetch(standard, TICKS - p.WINDOW)["steps"]),
            "refused": True,
        }
    else:
        raise ValueError("Unexpected full window")
    data["follow"] = recorded(cli, "resume", "watch.db", "source.db", SERIES)
    data["screen"] = display(site, screen, folder / "watch.db", folder / "source.db")


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        base.display.desktop() as screen,
    ):
        prev.calibrate(screen)
        with lab.isolated() as site:
            data = {
                "sources": sig,
                "template": screen.templates,
                "before": command(site, COUNT),
            }
            exercise(site, screen, data)
            data["after"] = command(site, COUNT)
            need(sig == sources() and data["before"] == data["after"])
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())
