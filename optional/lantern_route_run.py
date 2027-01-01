"""Shipping updates, public carts and agent decisions in an isolated local shop."""

import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import lantern_route as route

from . import lantern_route_shop as lab
from .lantern_guest_run import (
    COUNT,
    base,
    canonical,
    command,
    need,
    now,
    prev,
    recorded,
)
from .lantern_route_shop import CAPS, ROOT, SAMPLES, SCHEDULE, wp

FOCUS = ("04524", "63122")
AMOUNTS = (95000, 98000, 99000, 100000)
PANELS = {
    f"{code}-{total}exact": (f"LOC01  /  {code}", f"비회원 예시  {total:,}원")
    for code in FOCUS
    for total in AMOUNTS
}
PANELS["wrong"] = ("LOC02  /  04524", "비회원 예시  100,000원")


def sources():
    files = (
        "tools/lantern_route.py",
        "tools/lantern_route.php",
        "tools/lantern_route_cart.php",
        "tools/lantern_route_plugin.py",
        "woocommerce/offerwatch-tag/route.php",
        "tools/lantern_tag_local.py",
        "tools/lantern_tap.py",
        "tools/lantern_peak.py",
        "tools/lantern_bell.py",
        "optional/lantern_route.php",
        "optional/lantern_route_shop.py",
        "optional/lantern_route_run.py",
        "optional/lantern_route_native.php",
        "optional/lantern_guest_run.py",
        "optional/lantern_tap_shop.py",
        "optional/lantern_peak_run.py",
        "optional/lantern_rollcall_run.py",
        "optional/native_display.py",
        "research/lantern-route-plan.ko.md",
    )
    return {f: base.digest((ROOT / f).read_bytes()) for f in files} | {
        "wp-cli.phar": wp.CLI_PIN,
        **lab.shop.rt.PACKAGES,
    }


def native(site):
    return json.loads(
        site.run(
            wp.PHAR,
            "--skip-packages",
            "--no-color",
            "eval-file",
            ROOT / "optional/lantern_route_native.php",
            "10",
            "LOC01",
            guest=True,
        )
    )


def roster():
    return [
        {"slot": f"s{i:02d}b{j:02d}", "cap": cap, "code": code}
        for i, code in enumerate(SAMPLES)
        for j, cap in enumerate(CAPS)
    ]


def topology(state):
    return json.dumps(
        [[z["id"], z["order"], z["patterns"]] for z in state["zones"]],
        separators=(",", ":"),
    )


def run(site, device, panels, smoke):
    route.register(device, "demo", "ShopTrial", 10, "LOC01")
    entries = roster()
    route.add(device, "demo", entries)
    by_slot = {m["slot"]: m for m in entries}
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    journal = site.dir / "route.sqlite"
    rows = []
    native_cases = {}
    with route.tap.listen(site.dir) as sock, ThreadPoolExecutor(6) as pool:
        sock.settimeout(1.5)
        for i, config in enumerate(SCHEDULE[:4] if smoke else SCHEDULE):
            edit = recorded(lab.edit, site, config)
            need(sock.recv(16) == b"tap")
            packet = recorded(route.publish, journal, reader)
            msg, meta = packet[1]
            ack = recorded(route.receive, device, "demo", msg)
            duplicate = route.receive(device, "demo", msg)
            row = {
                "edit": edit,
                "public": packet,
                "agent": ack,
                "again": duplicate,
                "screens": {},
            }
            jobs = {}
            for claim in ack[1]["ready"]:
                member = by_slot[claim["slot"]]
                code = member["code"]
                if code in FOCUS and member["cap"] == 100000:
                    key = f"{code}-{claim['sample_krw']}"
                    need(
                        now() + 950 < min(edit[0] + 5000, msg["expires"])
                        and key + "exact" in PANELS
                    )
                    jobs[code] = pool.submit(
                        prev.store.shared.show, panels[code], key, edit[0] + 5000
                    )
            if i == 1:
                replay = recorded(route.publish, journal, reader, resume=True)
                need(replay[1][0] == msg and not replay[1][1]["checks"])
                row["resumed"] = replay
                need(route.receive(device, "demo", replay[1][0]) == duplicate)
            # Validation work is timed separately from the decisions.
            row["truth"] = list(
                pool.map(lambda code: recorded(reader.call, code), SAMPLES)
            )
            group = topology(msg["state"])
            if group not in native_cases:
                native_cases[group] = native(site)
            row["screens"] = {k: task.result(timeout=7) for k, task in jobs.items()}
            print(
                i,
                len(ack[1]["ready"]),
                ack[2] - edit[0],
                list(jobs),
                len(meta["checks"]),
                flush=True,
            )
            rows.append(row)
        if smoke:
            return {"rows": rows, "native": native_cases}
        route.withdraw(device, "demo", "s03b04")
        res = recorded(lab.edit, site, lab.frame(single=5000))
        need(sock.recv(16) == b"tap")
        change = route.publish(journal, reader)[0]
        after = route.receive(device, "demo", change)
        need(not any(r["slot"] == "s03b04" for r in after["ready"]))
        faults = {"edit": res, "notice": change, "after": after}
        # A second manager edit during confirmation must invalidate the first snapshot.
        lab.edit(site, lab.frame(single=4000))
        original = reader.call

        def moved(code=None):
            d = original(code)
            if code:
                lab.edit(site, lab.frame(single=4000, code="04524"))
            return d

        def refused():
            try:
                route.publish(journal, reader)
            except ValueError:
                return True
            return False

        with patch.object(reader, "call", moved):
            faults["changed_during"] = refused()
        faults["missed_two"] = refused()
        need(faults["changed_during"] and faults["missed_two"])
    return {"rows": rows, "native": native_cases, "faults": faults}


def measure(smoke):
    sig = sources()
    with (
        lab.isolated() as site,
        tempfile.TemporaryDirectory() as temp,
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = {code: stack.enter_context(base.display.desktop()) for code in FOCUS}
        for screen in screens.values():
            prev.calibrate(screen)
        data = {
            "sources": sig,
            "store": site.initial,
            "activation": site.activation,
            "plugin": base.digest(lab.plugin.package()),
            "before": command(site, COUNT),
            "templates": {k: s.templates for k, s in screens.items()},
        }
        data.update(run(site, Path(temp) / "watches.db", screens, smoke))
        data["after"] = command(site, COUNT)
        need(sig == sources())
        return data


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    result = measure(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-route-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(result))
        print(f.name, result["before"], result["after"])
