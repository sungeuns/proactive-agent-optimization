"""From WC product save through native public delta, guest check and exact screen."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from unittest.mock import patch

from tools import lantern_channel as channel
from tools.lantern_bulletin_agent import Subscription, fragment
from tools.lantern_channel_plain import plain

from . import lantern_bulletin_run as run
from . import lantern_channel_clock as clock
from .lantern_channel_shop import lab, millis, read, require
from .lantern_discovery import sha

s = clock.s
CASES = "examples/lantern/channel.json"
GROUPS = ("open-a", "open-b", "short-a", "short-b")
MODES = ("context", "rule", "model", "mixed", "marker")
PLAN = "research/lantern-channel-display-plan.ko.md"


def sources():
    files = (
        PLAN,
        CASES,
        "tools/lantern_channel.py",
        "tools/lantern_channel_plain.py",
        "tools/lantern_bulletin.py",
        "tools/lantern_bulletin_agent.py",
        "tools/lantern_cart.py",
        "optional/lantern_channel_run.py",
        "optional/lantern_bulletin_run.py",
        "optional/lantern_bulletin_model.py",
        "optional/native_display.py",
        "optional/lantern_infer.py",
        "optional/announcement_model.py",
        "optional/intent.py",
    )
    return clock.sources() | {f: sha(f) for f in files}


def events(group):
    require(
        group in GROUPS
        and sha(CASES)
        == "c168b5cb0d9b547340cb456de17ded243b9dd9f63404556580e5df8105eb4d41"
        and sha("tools/lantern_channel_plain.py")
        == "4703f6661e89ddbcdb383525dd95351a65dfddc4deff5fc239398ef3271b484b",
        "Frozen controls",
    )
    data = read(CASES)
    cases = data[:10] if group.endswith("a") else data[10:]
    if group.startswith("short"):
        cases = cases[::-1]
    return [(case, "sale") for case in cases] + [
        (data[0], k)
        for k in {"open-a": run.CONTROLS[:2], "open-b": run.CONTROLS[2:]}.get(group, ())
    ]


def observe(client, path):
    reply = HTTPConnection.getresponse
    totals = []

    def record(c):
        result = reply(c)
        totals.append(int(result.getheader("X-WP-Total")))
        return result

    with patch.object(HTTPConnection, "getresponse", record):
        rows, bill = s.fetch(client, path)
    require(len(totals) == 1, "Unexpected connection")
    return channel.Page("local", path, True, totals[0], rows), {
        **bill,
        "total": totals[0],
        "path": path,
        "rows": rows,
    }


def compete(screens, grant, result, watch, client, choose, pools):
    original = run.notice.Notice.choose
    body = result.html or ""
    stripped = body.replace(' data-ow-code=""', "").replace(" data-ow-code", "")
    try:
        forms = {"plain": fragment(stripped), "marker": fragment(body)}
        parsed = {k: run.notice.parse(v, lab.SKU) for k, v in forms.items()}
        ready = (
            all(n.source == k for k, n in parsed.items())
            and parsed["plain"].text == parsed["marker"].text
        )
    except ValueError:
        ready = False

    def select(notice, policy, answer=None):
        if policy == "rule":
            return plain(stripped, watch.sku)
        if policy == "merchant":
            return channel.candidate(
                result, watch, now=millis(), permitted=grant["allowed"]
            )
        return original(notice, policy, answer)

    with patch.object(run.notice.Notice, "choose", select):
        measures, trace = run.compete(
            *screens,
            {**grant, "allowed": grant["allowed"] and ready},
            forms if ready else {},
            choose,
            client,
            pools,
        )
    return measures, trace, stripped


def trial(ask, client, group, case, kind, screens, choose, pools):
    short = group.startswith("short")
    life = 3 if short or kind == "expired" else 12
    delay = 4000 if kind == "expired" else 2000 if short else 1000
    registered = millis()
    grant = {
        "start": registered,
        "until": registered + 30000,
        "zone": "JP" if kind == "shipping" else "KR",
        "allowed": True,
    }
    addr = lab.h.lab.address(grant["zone"])
    initial, bill = s.fetch(client, s.path([client.pid]))
    (item,) = initial
    require(item["sku"] == lab.SKU and item["id"] == client.pid, "Wrong registration")
    watch = Subscription(
        "local",
        client.pid,
        lab.SKU,
        grant["zone"],
        addr["state"],
        addr["postcode"],
        lab.TARGET,
        registered,
        grant["until"],
    )
    issued = s.publish(ask, client, case, kind, life)
    code, end = issued["code"], issued["end"]
    truth = lab.quote(client, code, grant, end)
    require(
        truth["total"] == {"shipping": 109200, "denied": None}.get(kind, lab.TARGET),
        "Unexpected reference total",
    )
    if kind == "revoked":
        grant["allowed"] = False
    tick = bill["start"] + delay
    time.sleep(max(0, tick - millis()) / 1000)
    reads = []

    def fetch(path):
        page, record = observe(client, path)
        reads.append(record)
        return page

    response = channel.poll(
        watch,
        item["permalink"],
        bill["start"],
        clock=millis,
        permitted=lambda: grant["allowed"],
        fetch=fetch,
    )
    outcome, trace, control = compete(
        screens, grant, response, watch, client, choose, pools
    )
    if any(trace.values()):
        gold = run.calibrate(*screens, code)
    for k, row in outcome["lanes"].items():
        samples = trace[k]
        if samples:
            row["first"], row["ms"] = run.longest(samples, gold[k], end * 1000)
            row["different"] = any(
                x not in (gold[k], screens[1][k]) for _, x in samples
            )
        else:
            row.update(first=None, ms=0, different=False)
    check = None
    if reads:
        ask("versions", channel={"id": client.pid, "form": "plain"})
        plain_items, post = s.fetch(client, s.path([client.pid]))
        check = {
            **post,
            "item": plain_items[0],
            "equal": plain_items[0]["short_description"] == control,
        }
    return {
        "case": case["id"],
        "kind": kind,
        "grant": grant,
        "initial": item,
        "registration": bill,
        "seller": issued,
        "truth": truth,
        "tick": tick,
        "poll": reads,
        "state": response.state,
        "cursor": response.cursor,
        "contrast": check,
        **outcome,
    }


def measure(group):
    hashes = sources()
    rows = []
    with (
        patch.object(run, "MODES", MODES),
        run.model.reader() as choose,
        s.shop() as (ask, versions, client, _),
        run.desktops() as screens,
        ThreadPoolExecutor(1) as model,
        ThreadPoolExecutor(1) as cart,
    ):
        choose("관심 상품 TEST-05\nTEST-05 전용 새 쿠폰 TEST0000\nA = TEST0000")
        for case, kind in events(group):
            row = trial(ask, client, group, case, kind, screens, choose, (model, cart))
            print(
                group,
                case["id"],
                kind,
                row["state"],
                row["seller"]["end"] * 1000 - row["start"],
                [k for k, r in row["lanes"].items() if r["ms"] >= 500],
                flush=True,
            )
            rows.append(row)
        require(hashes == sources(), "Source drift")
        return {
            "group": group,
            "versions": versions,
            "orders": ask("orders")["count"],
            "requests": client.count,
            "sources": hashes,
            "rows": rows,
        }


if __name__ == "__main__":
    for group in sys.argv[1:]:
        clock.keep(measure(group))
