"""Real WooCommerce catalog, lab TLS, four unrelated notification desktops."""

import base64
import json
import os
import subprocess
import sys
import time
import zlib
from contextlib import ExitStack

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_bulletin_cli as cli

from . import catch_renew_bulletin_native_live as lab
from . import catch_renew_bulletin_tls as tls
from . import native_display as nd

CASES = {
    "one": 1,
    "ten": 10,
    "hundred": 100,
    "full": 300,
    "overflow": 301,
    "long": 1,
    "late": 1,
    "fee": 1,
    "cancel": 1,
    "lower": 1,
}


def wait(instant):
    time.sleep(max(0, instant - time.time()))


def worker():
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith(
        "unix:path=/tmp/offer-screen-"
    )
    port, uid, lane, folder, action, first = json.load(sys.stdin)
    api.wire.connect = tls.route(port)
    os.environ["SSL_CERT_FILE"] = tls.CERT
    argv = [action, tls.SITE, "--state", folder]
    if action == "add":
        argv += [
            "--sku",
            "CL-301",
            "--id",
            str(uid),
            "--budget",
            "100000",
            "--hours",
            "24",
        ]
    else:
        argv += ["--notify"]
    args = cli.parser().parse_args(argv)
    reads = []
    events = []

    def fetch(path):
        begin = tls.ms()
        address = path if path == api.CATALOG else tls.PATHS[lane]
        if address in (api.CATALOG, api.BULLETIN):
            page = api.transport(tls.SITE, address)
        else:
            page = tls.control(address, port)
        reads.append(
            [
                address,
                begin,
                tls.ms(),
                page.at,
                page.next,
                page.more,
                len(page.items),
                page.items.get(uid),
            ]
        )
        return page

    wait(first)
    cli.execute(
        args,
        fetch,
        output=lambda obj: events.append([tls.ms(), obj]),
        interval=9,
        limit=2,
    )
    print(json.dumps({"reads": reads, "events": events}))


def calibrate(screen):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    templates = {}

    def snap(label):
        templates[label] = base64.b64encode(zlib.compress(screen.pixels())).decode()

    snap("blank")
    for label, total in [
        ("exact", 100000),
        ("wrong", 100001),
        ("lower", 99000),
        ("exact", 100000),
    ]:
        nd.PANEL[label] = (
            "OfferWatch   /   CL-301",
            f"공개가 + 배송비  ·  {total:,}원",
        )
        handle = screen.send(label)
        digest = screen.stable(blank)
        assert screen.templates.get(digest, label) == label
        screen.templates[digest] = label
        snap(label)
        screen.close(handle)
        assert screen.stable(digest) == blank
    assert len(screen.templates) == 4
    return templates


def trial(stack, shop, bridge, screens, case, prior):
    run, _, _, ids = shop
    tlsport, entries, _ = bridge
    uid = ids[-1]
    count = CASES[case]

    def spawn(lane, action, first=0):
        p = stack.enter_context(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_renew_bulletin_live",
                    "worker",
                ],
                env=screens[lane].env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        json.dump([tlsport, uid, lane, "/tmp/" + case + lane, action, first], p.stdin)
        p.stdin.close()
        return p

    def read(p):
        assert p.wait(timeout=20) == 0
        return json.load(p.stdout)

    if prior:
        run("terms", ids=ids[-prior:], sale=None, stock=7, shipping=5000)
    entries.clear()
    add = {k: read(spawn(k, "add")) for k in tls.LANES}
    assert len(entries) == 4
    enrollment = entries.copy()
    entries.clear()
    # Allow additional time to commit larger simultaneous sales before any reader starts.
    start = int(time.time() + 5.8 + 0.021 * count)
    end = start + (9 if case == "long" else 4)
    first = start - 3 + 0.12
    params = {"ids": ids[-count:], "sale": 95000, "start": start, "end": end}
    if case != "late":
        run("terms", **params)
    assert time.time() < first - 0.2
    agents = {k: spawn(k, "follow", first) for k in tls.LANES}
    changed = None
    updates = {
        "fee": {"shipping": 5001},
        "lower": {"sale": 94000},
        "cancel": {"sale": None},
    }
    if case in updates or case == "late":
        wait(first + 1.45)
        if case == "late":
            run("terms", **params)
        else:
            run("terms", id=uid, **updates[case])
        changed = tls.ms()
        assert time.time() < start
    samples = []
    wait(start - 0.35)
    # The comparison covers both the offer and the later unscheduled poll.
    while time.time() < max(end + 0.5, first + 10.6):
        samples.append([tls.ms(), *[screens[k].state() for k in tls.LANES]])
        time.sleep(0.035)
    replies = {k: read(p) for k, p in agents.items()}
    print(
        case,
        [(v["events"][-1][1]["status"], len(v["reads"])) for v in replies.values()],
        {label for row in samples for label in row[1:]},
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "count": count,
        "start": start,
        "end": end,
        "change": changed,
        "enrollment": enrollment,
        "add": add,
        "requests": entries.copy(),
        "lanes": replies,
        "frames": samples,
    }


def main():
    assert tls.private()
    if sys.argv[1:] == ["worker"]:
        worker()
        return
    assert (
        not {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"}
        & os.environ.keys()
    )
    names = {
        "--smoke": ["one"],
        "--edges": ["late", "fee", "cancel", "lower", "long"],
        "--main": ["one", "ten", "hundred", "full", "overflow"],
    }
    cases = names[sys.argv[1]] if sys.argv[1:] else list(CASES)
    with ExitStack() as stack:
        screens = {k: stack.enter_context(nd.desktop()) for k in tls.LANES}
        artwork = [calibrate(s) for s in screens.values()]
        assert all(v == artwork[0] for v in artwork)
        shop = stack.enter_context(lab.shop(301))
        bridge = stack.enter_context(tls.bridge(shop[1], shop[2]))
        assert lab.request(shop[1], shop[2])[0] == 200
        records = []
        prior = 0
        for name in cases:
            with ExitStack() as trial_stack:
                records.append(trial(trial_stack, shop, bridge, screens, name, prior))
            prior = CASES[name]
        result = {
            "versions": shop[0]("versions"),
            "tls": bridge[-1],
            "pixels": screens["plain"].templates,
            "templates": artwork[0],
            "records": records,
        }
        print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
