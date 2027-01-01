"""A real local store, deliberately lost changes and an isolated OpenClaw exec tool."""

import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import lantern_flash as flash
from tools import lantern_flash_publish as seller

from . import lantern_flash_host as runner
from . import lantern_route_run as ref
from .lantern_route_run import (
    COUNT,
    FOCUS,
    PANELS,
    ROOT,
    SAMPLES,
    SCHEDULE,
    base,
    canonical,
    command,
    lab,
    need,
    now,
    prev,
    recorded,
    roster,
    route,
    wp,
)

LOSS = (2, 6, 13, 17)
EXTRA = (
    "tools/lantern_flash.py",
    "tools/lantern_flash_publish.py",
    "optional/lantern_flash_run.py",
    "optional/lantern_flash_host.cjs",
    "optional/lantern_flash_host.py",
    "research/lantern-flash-plan.ko.md",
    "research/lantern-flash-repeat-plan.ko.md",
)


def sources():
    return ref.sources() | {f: base.digest((ROOT / f).read_bytes()) for f in EXTRA}


def resend(folder, msg):
    time.sleep(0.4)
    return recorded(seller.repeat, folder, msg)


def process(site, folder, screens, h, retry):
    local = folder / "local.db"
    members = roster()
    by_slot = {w["slot"]: w for w in members}
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    rows = []
    with route.tap.listen(site.dir) as sock, ThreadPoolExecutor(6) as pool:
        sock.settimeout(2)
        for seq, config in enumerate(SCHEDULE, 1):
            edit = recorded(lab.edit, site, config)
            need(sock.recv(16) == b"tap")
            full = recorded(route.publish, site.dir / "route.sqlite", reader)
            packet = full[1][0]
            notice = recorded(seller.ingest, site.dir, packet)
            msg = notice[1]
            row = {"edit": edit, "full": full, "notice": notice, "screens": {}}
            jobs = {}
            need(packet["seq"] == seq)
            if seq == 1:
                registration = seller.latest(site.dir) | {"watches": members}
                row["init"] = recorded(h.call, "init", registration)
                row["initial"] = recorded(h.call, "pending", seller.latest(site.dir))
                need(
                    row["init"][1] == flash.handle(local, "demo", "init", registration)
                )
            extra = pool.submit(resend, site.dir, msg) if msg and retry else None
            if msg and (retry or seq not in LOSS):
                if retry and seq in LOSS:
                    row["repeat"] = extra.result(timeout=2)
                    need(msg == row["repeat"][1])
                need(msg == seller.latest(site.dir, True))
                row["direct_accept"] = recorded(
                    flash.handle, local, "demo", "accept", msg
                )
                row["direct"] = recorded(
                    flash.handle, local, "demo", "pending", seller.latest(site.dir)
                )
                row["accept"] = recorded(h.call, "accept", msg)
                result = row["host"] = recorded(
                    h.call, "pending", seller.latest(site.dir)
                )
                ready = result[1]["ready"]
                need(result[1] == row["direct"][1] and row["host"][2] < msg["expires"])
                limit = min(edit[0] + 5000, msg["expires"])
                for claim in ready:
                    member = by_slot[claim["slot"]]
                    code = member["code"]
                    if code in FOCUS and member["cap"] == 100000:
                        key = f"{code}-{claim['sample_krw']}"
                        need(now() + 825 < limit and key + "exact" in PANELS)
                        jobs[code] = pool.submit(
                            prev.store.shared.show, screens[code], key, limit
                        )
                if ready:
                    ack = {"seq": seq, "slots": [r["slot"] for r in ready]}
                    row["ack"] = recorded(h.call, "ack", ack)
                    flash.handle(local, "demo", "ack", ack)
                if retry and seq not in LOSS:
                    row["repeat"] = extra.result(timeout=2)
                    need(msg == row["repeat"][1])
                    row["duplicate"] = recorded(h.call, "accept", row["repeat"][1])
                    row["silence"] = recorded(
                        h.call, "pending", seller.latest(site.dir)
                    )
            row["truth"] = list(
                pool.map(lambda code: recorded(reader.call, code), SAMPLES)
            )
            row["screens"] = {
                code: future.result(timeout=6) for code, future in jobs.items()
            }
            rows.append(row)
            print(
                seq,
                "lost"
                if seq in LOSS
                else len(row.get("host", [0, {"ready": []}])[1]["ready"]),
                list(jobs),
                row["host"][2] - notice[2] if "host" in row else "-",
                flush=True,
            )
        withdrawn = recorded(h.call, "withdraw", {"slot": "s03b04"})
        lab.edit(site, lab.frame(single=5000))
        need(sock.recv(16) == b"tap")
        next_packet = route.publish(site.dir / "route.sqlite", reader)[0]
        msg = seller.ingest(site.dir, next_packet)
        stored = recorded(h.call, "accept", msg)
        after = recorded(h.call, "pending", seller.latest(site.dir))
        need([w["slot"] for w in after[1]["ready"]] == ["s03b11"])
        pending = recorded(h.call, "pending", seller.latest(site.dir))
        ack = recorded(h.call, "ack", {"seq": 26, "slots": ["s03b11"]})
        final = recorded(h.call, "pending", seller.latest(site.dir))
        return {
            "rows": rows,
            "withdrawal": [
                withdrawn,
                next_packet,
                msg,
                stored,
                after,
                pending,
                ack,
                final,
            ],
        }


def measure(retry):
    sig = sources()
    with (
        runner.host() as h,
        lab.isolated() as site,
        tempfile.TemporaryDirectory() as t,
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = {key: stack.enter_context(base.display.desktop()) for key in FOCUS}
        for screen in screens.values():
            prev.calibrate(screen)
        evidence = {
            "sources": sig,
            "runtime": h.versions(),
            "store": site.initial,
            "activation": site.activation,
            "before": command(site, COUNT),
            "templates": {k: s.templates for k, s in screens.items()},
        }
        evidence["retry"] = retry
        evidence.update(process(site, Path(t), screens, h, retry))
        evidence["after"] = command(site, COUNT)
        need(evidence["before"] == evidence["after"] and sig == sources())
    return evidence


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--retry"]))
    data = measure(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-flash-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
