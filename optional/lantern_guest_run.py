"""Time fresh guest checks in a temporary WooCommerce shop."""

import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import lantern_guest as guest

from . import lantern_tap_run as prior
from .lantern_tap_run import (
    PLAN,
    ROOT,
    WATCH,
    base,
    canonical,
    need,
    now,
    prev,
    recorded,
    shop,
    tap,
)

LIMITS = [
    96000,
    97000,
    98000,
    99000,
    100000,
    100001,
    101000,
    102000,
    103000,
    104000,
] * 10
SCREEN = LIMITS.index(100000)
PANELS = {
    k: ("비회원 예시 / " + title.split()[-1], text)
    for k, (title, text) in prev.PANELS.items()
}
ORDER = ("solo", "pool", "public", "public", "pool", "solo")
METER = r"echo wp_json_encode([OfferWatch\Tag\tap_read(10),get_num_queries()]);"
COUNT = r"""
global $wpdb;
$c=$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}woocommerce_sessions");
if (!is_numeric($c) || $wpdb->last_error) exit(2);
echo wp_json_encode(['sessions'=>(int)$c,'orders'=>count(wc_get_orders(['limit'=>1,'return'=>'ids','status'=>'any']))]);
"""


def sources():
    return prior.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "tools/lantern_guest.py",
            "tools/lantern_guest.php",
            "optional/lantern_guest_run.py",
            "research/lantern-guest-plan.ko.md",
            "optional/lantern_rollcall_run.py",
        )
    }


def command(site, code):
    return json.loads(
        site.run(
            shop.wp.PHAR, "--skip-packages", "--no-color", "eval", code, guest=True
        )
    )


def members(folder, label, budgets):
    paths = []
    for i, amount in enumerate(budgets):
        path = folder / f"{label}-{i}.db"
        guest.join(path, WATCH, amount)
        paths.append(path)
    return paths


def instrument(site, row):
    def read():
        value, count = command(site, METER)
        row.append(count)
        return value

    return read


def checked(site, out):
    def request(msg):
        record = recorded(
            guest.quote, [*site.php, shop.wp.PHAR], site.site, site.env, msg
        )
        out.append(record)
        return record[1]

    return request


def sequence(site, folder, screen):
    hosts = {k: members(folder, k, LIMITS) for k in ("public", "demand")}
    queries = []
    rows = []
    with (
        closing(tap.events(site.dir, instrument(site, queries))) as feed,
        ThreadPoolExecutor(2) as pool,
    ):
        for i, change in enumerate(PLAN):
            row = {"at": now()}
            if change:
                row["edit"] = recorded(site.apply, *change)
            event = row["event"] = next(feed)
            row["queries"] = queries[-1]
            msg = event["notice"]
            close = row["close"] = (row["at"] if change else event["start"]) + 5000
            task = None
            if msg:
                for key in (
                    ("public", "demand") if msg["seq"] % 2 else ("demand", "public")
                ):
                    arm = row[key] = {"proofs": [], "start": now()}
                    fetch = checked(site, arm["proofs"])
                    public = key == "public"
                    data = guest.packet(msg, fetch) if public else msg
                    arm["bytes"] = len(tap.encode(data)) + 1

                    def consume(key=key, data=data, public=public, fetch=fetch):
                        return guest.process(
                            hosts[key], "demo", data, None if public else fetch
                        )

                    report = arm["report"] = consume()
                    arm["stop"] = now()
                    need(not report["held"])
                    selected = [r for r in report["ready"] if r["slot"] == SCREEN]
                    if public and selected:
                        need(now() + 900 < min(close, selected[0]["use_before_ms"]))
                        task = pool.submit(
                            prev.store.shared.show,
                            screen,
                            f"LOC01-{selected[0]['sample_krw']}",
                            close,
                        )
                    arm["again"] = consume()
                    need(not arm["again"]["ready"] and not arm["again"]["held"])
            row["truth"] = recorded(site.cart)
            row["finish"] = now()
            need(row["finish"] < close)
            if task:
                row["screen"] = task.result(timeout=7)
            rows.append(row)
            print(
                "changes",
                i,
                event["cause"],
                tap.total(event["read"]),
                row["finish"] - row["at"],
                len(row.get("public", {}).get("report", {}).get("ready", [])),
                flush=True,
            )
    return rows


def burst(site, folder, smoke):
    # Reset to the high price, then make a fresh offer for each arm.
    queries = []
    runs = []
    order = ("public",) if smoke else ORDER
    hosts = members(folder, "burst", [100000] * 100)
    with closing(tap.events(site.dir, instrument(site, queries))) as feed:
        for i, key in enumerate(order):
            row = {"mode": key}
            row["rise"] = recorded(site.apply, 95000, 7000, 200000, "auto")
            row["high"] = next(feed)
            if i == 0:
                msg = row["high"]["notice"]
                need(msg["seq"] == 1)
                result = guest.process(hosts, "demo", guest.packet(msg, None))
                need(
                    result
                    == {"seq": 1, "held": [], "ready": [], "profile": guest.PROFILE}
                )
            else:
                need(not row["high"]["notice"])
            row["fall"] = recorded(site.apply, 95000, 5000, 200000, "auto")
            close = row["fall"][0] + 5000
            row["low"] = next(feed)
            row["queries"] = queries[-2:]
            msg = row["low"]["notice"]
            need(msg["seq"] == i + 2)

            def work(j, key=key, close=close, msg=msg):
                group = hosts if key == "public" else [hosts[j]]
                result = {"slot": j, "start": now(), "proofs": []}
                if result["start"] >= close:
                    return None
                fetch = checked(site, result["proofs"])
                report = (
                    guest.process(group, "demo", guest.packet(msg, fetch))
                    if key == "public"
                    else guest.process(group, "demo", msg, fetch)
                )
                result.update(report=report, stop=now())
                return result

            with ThreadPoolExecutor(4 if key == "pool" else 1) as server:
                attempts = list(
                    server.map(work, range(1 if key == "public" else len(hosts)))
                )
            row["attempts"] = [r for r in attempts if r]
            # Catch up unserved slots after measurement, without confirming them.
            row["synced"] = [
                guest.accept(path, "demo", msg)["decision"] for path in hosts
            ]
            row["truth"] = recorded(site.cart)
            runs.append(row)
            print(
                "burst",
                key,
                len(row["attempts"]),
                row["truth"][-1] - row["fall"][0],
                flush=True,
            )
    return runs


def attempt(site, msg):
    try:
        guest.quote([*site.php, shop.wp.PHAR], site.site, site.env, msg)
    except ValueError:
        return "held"
    raise ValueError("Expected a hold")


def race(site):
    def write(fee):
        return site.apply(95000, fee, 200000, "auto")

    with closing(tap.events(site.dir, site.read)) as feed:
        write(7000)
        high = next(feed)
        write(5000)
        msg = next(feed)["notice"]
        good = checked(site, [])(msg)
        write(6000)
        dirty = attempt(site, msg)
        fresh = next(feed)
        write(5000)
        again = next(feed)["notice"]
        stale = attempt(site, msg)
        repeat = checked(site, [])(again)
        need(now() < msg["expires"] * 1000)
        return {
            "high": high["read"],
            "msg": msg,
            "good": good,
            "dirty": dirty,
            "fresh": fresh["read"],
            "again": again,
            "stale": stale,
            "repeat": repeat,
            "finish": now(),
        }


def measure(kind):
    sig = sources()
    with shop.isolated() as site, tempfile.TemporaryDirectory() as tmp:
        data = {
            "sources": sig,
            "activation": site.activation,
            "store": site.initial,
            "plugin": base.digest(shop.plugin.package()),
            "before": command(site, COUNT),
            "kind": kind,
        }
        folder = Path(tmp)
        if kind == "sequence":
            with (
                patch.dict(base.display.PANEL, PANELS),
                patch.object(prev, "PANELS", PANELS),
                base.display.desktop() as screen,
            ):
                prev.calibrate(screen)
                data["templates"] = screen.templates
                data["rows"] = sequence(site, folder, screen)
        else:
            data["runs"] = burst(site, folder, kind == "smoke")
            data["race"] = race(site)
        data["after"] = command(site, COUNT)
        print(data["before"], data["after"])
        need(data["after"]["orders"] == 0 and sig == sources())
        return data


if __name__ == "__main__":
    need(len(sys.argv) == 2 and sys.argv[1] in ("smoke", "sequence", "burst"))
    data = measure(sys.argv[1])
    with tempfile.NamedTemporaryFile(
        prefix="ow-guest-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
