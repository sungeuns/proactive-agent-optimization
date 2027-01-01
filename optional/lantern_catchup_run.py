"""Replay actual merchant cuts on return, separate cache failure and transaction failure."""

import json
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tools import lantern_catchup as mirror

from . import lantern_catchup_wire as channel
from . import lantern_folio_run as prior
from .lantern_folio_run import (
    ACTIVE,
    ALL,
    CATALOG,
    DURATION,
    MIME,
    WATCH,
    base,
    build,
    calibrate,
    host,
    lab,
    need,
    now,
    pid,
    recorded,
    show,
    wait,
    window,
    wire,
)

MODES = ("html", "full", "last", "three", "resume", "direct")
GAPS = (1, 2, 3, 1) + (1, 2, 3, 4, 6, 8) * 2 + (1, 3, 1, 3, 2, 4, 1, 6, 1, 2)
FAULTS = ["clean"] * 16 + [
    k for k in ("stale", "missing", "before", "after", "shared") for _ in range(2)
]
PHP = base.ROOT / "optional/lantern_catchup_buddy.php"
WORKER = PHP.with_name("lantern_catchup_worker.py")
ROUTE = prior.ROUTE.replace("folio", "catchup")
AGE = 6000


def sources():
    return prior.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-catchup-plan.ko.md",
            "tools/lantern_catchup.py",
            "optional/lantern_catchup_wire.py",
            "optional/lantern_catchup_run.py",
            "optional/lantern_catchup_worker.py",
            "optional/lantern_catchup_buddy.php",
            "optional/lantern_catchup.php",
        )
    }


def normalize(raw):
    rows = []
    for row in raw:
        price = row["prices"]
        need(price["currency_code"] == "KRW" and price["price"].isdigit())
        rows.append([row["id"], row["sku"], int(price["price"])])
    return sorted(mirror.table(rows).values())


def render(raw):
    return (
        "<h1>할인 상품</h1><ul>"
        + "".join(
            f'<li><a href="/?p={n}">{sku}</a> {amount:,}원</li>'
            for n, sku, amount in normalize(raw)
        )
        + "</ul>"
    ).encode()


def parse(raw):
    matches = re.findall(
        r'<li><a href="/\?p=([0-9]+)">([A-Z0-9]+)</a> ([0-9,]+)원</li>', raw.decode()
    )
    rows = [[int(n), sku, int(price.replace(",", ""))] for n, sku, price in matches]
    need(len(rows) == raw.count(b"<li>"))
    mirror.table(rows)
    return rows


def issue(history, stage, older):
    t = stage["t"]
    fault = FAULTS[t]
    source = stage["catalog"][1]
    published = source["editions"]
    for cut in published:
        history.append(cut["rows"])
    seq = len(history) - 1
    now_rows = normalize(source["one"]["rows"] + source["two"]["rows"])
    need(now_rows == history[-1])
    stamp = published[-1]["clock"]
    notices = {}
    for count in (1, 3):
        raw = mirror.publish(
            "demo", seq, stamp, history[-count - 1 :], approved=True, truth=now_rows
        )
        if fault == "stale":
            raw = older[count]
        if fault in ("missing", "shared"):
            msg = mirror.decode(raw)
            msg["changes"] = [r for r in msg["changes"] if r[0] != pid(ALL[t])]
            if fault == "shared":
                wrong = [r for r in now_rows if r[0] != pid(ALL[t])]
                msg.update(total=len(wrong), hash=mirror.digest(wrong))
            raw = mirror.encode(msg)
        notices[count] = raw
    return notices, seq


def decide(source, mode, at, notices, previous, fetch):
    proofs = []

    def tx(kind, raw, path):
        body, proof = fetch(kind, raw, path)
        proofs.append({**proof, "target": path})
        return body

    def full():
        parts = []
        for k in ("one", "two"):
            r = source[k]
            parts += normalize(
                json.loads(tx("json", mirror.encode(r["rows"]), r["path"]))
            )
        mirror.table(parts)
        return sorted(parts)

    reason = mode
    restored = None
    if mode == "html":
        rows = []
        for page, k in enumerate(("one", "two"), 1):
            rows += parse(tx("html", render(source[k]["rows"]), f"/sale?page={page}"))
    elif mode == "full":
        rows = full()
    elif mode == "direct":
        response = source[mode]
        path = response["path"]
        need(parse_qs(urlsplit(path).query)["include"] == [",".join(map(str, WATCH))])
        rows = normalize(json.loads(tx("json", mirror.encode(response["rows"]), path)))
    else:
        count = 1 if mode == "last" else 3
        raw = tx("json", notices[count], f"/recent/{count}")
        try:
            msg = mirror.parse(raw, shop="demo", now=at, age=AGE)
        except ValueError:
            reason = "stale"
            msg = None
        if mode == "resume":
            old_seq, old_rows, jobs = previous
            need(not jobs)
            if msg:
                reason, restored = mirror.restore(old_rows, old_seq, msg)
            if restored is None:
                restored = full()
            rows = mirror.difference(old_rows, restored)
        else:
            rows = msg["changes"] if msg else []
    return mirror.pick(rows, WATCH), proofs, reason, restored


def store_and_restart(path, seq, old, rows, fault):
    attempts = []
    for trial in (fault, "clean"):
        command = {
            "seq": seq,
            "previous": old,
            "rows": rows,
            "fault": trial,
            "allowed": WATCH,
        }
        process = subprocess.run(
            [sys.executable, "-I", "-B", WORKER, path],
            input=mirror.encode(command),
            stdout=subprocess.PIPE,
            check=False,
            timeout=6,
        )
        code = process.returncode
        need(code == {"before": 91, "after": 92}.get(trial, 0))
        current, items, jobs = mirror.snapshot(path, "demo")
        attempts.append([code, current, mirror.digest(items), jobs])
        if current == seq:
            need(items == rows)
            return attempts
        need(current == old and code == 91)
    raise ValueError("No commit")


def trial(ask, buddy, screens, pool, index, case):
    with tempfile.TemporaryDirectory(
        prefix="ow-catchup-", dir=base.ROOT / "artifacts"
    ) as d:
        return sequence(ask, buddy, screens, pool, case, Path(d) / "mirror.sqlite")


def sequence(ask, buddy, screens, pool, case, path):
    data = {"case": case, "reads": [], "stages": []}
    jobs = []

    def event(s, job=None, start=None):
        return recorded(ask, "catchup", id=pid(s), op="time", job=job, start=start)

    def cart(s):
        return recorded(ask, "lead_woo", op="cart", id=pid(s))

    def check(mode, s, row, period):
        row["cart"] = cart(s)
        at = row["decision"] = now()
        need(period)
        if host.eligible(
            row["cart"][1] | {"quantity": 1},
            s,
            row["db"]["price"],
            100000,
            now=at,
            start=period[0],
            end=period[1],
            allowed=s in ACTIVE,
            notified=row["db"]["notified"],
        ):
            row["screen"] = show(screens[mode], s, period[1])

    def scan(t, requests):
        want = sorted({s for group in requests.values() for s in group})
        pages = recorded(ask, "pages", ids=[pid(s) for s in want])
        need([p["sku"] for p in pages[1]] == want)
        table = {p["sku"]: p for p in pages[1]}
        rows = []
        data["reads"].append({"t": t, "pages": pages, "users": rows})
        order = MODES[t % 6 :] + MODES[: t % 6]
        # One price read per account per round before a second one for any policy.
        for turn in range(max(map(len, requests.values()))):
            for k in order:
                if turn >= len(requests[k]):
                    continue
                sku = requests[k][turn]
                key = k + "-" + sku
                body, proof = wire.fetch("product", build(table[sku]))
                reply = lab.exchange(buddy, [key, body.decode()])
                need(reply["key"] == key)
                row = {"db": reply, "wire": proof}
                rows.append(row)
                if reply["notified"]:
                    jobs.append(pool.submit(check, k, sku, row, window(table[sku])))

    scan(-1, {k: ALL for k in MODES})
    data["revoked"] = now()
    data["prepare"] = recorded(ask, "catchup", op="set", id=10, left=100, right=80)
    data["initial"] = recorded(
        ask, "catchup", op="read", id=10, left=100, right=80, gap=1
    )
    initial = data["initial"][1]
    history = [initial["editions"][0]["rows"]]
    baseline, bootstrap, _, _ = decide(initial, "full", now(), {}, None, channel.fetch)
    need(
        not baseline
        and history[0] == normalize(initial["one"]["rows"] + initial["two"]["rows"])
    )
    data["bootstrap"] = bootstrap
    mirror.accept(
        path, shop="demo", seq=0, rows=history[0], previous=None, watches=WATCH
    )
    older = {}
    for t, s in enumerate(ALL):
        gap, fault = GAPS[t], FAULTS[t]
        stage = {"t": t, "branch": s, "receipts": {}}
        data["stages"].append(stage)
        sale = t >= 2
        at = stage["epoch"] = (now() // 1000 + 2) * 1000
        if sale:
            stage["scheduled"] = event(s, start=at // 1000)
        need(now() < at)
        wait(at)
        if sale:
            stage["start"] = event(s, "start")
        stage["catalog"] = recorded(
            ask, "catchup", op="read", id=pid(s), left=100, right=80, gap=gap
        )
        stage["control"] = cart(s)
        notices, seq = issue(history, stage, older)
        if fault != "stale":
            older = notices
        requests = {}
        previous = mirror.snapshot(path, "demo")
        stage["prior"] = [previous[0], mirror.digest(previous[1])]
        for mode in MODES:
            begin = now()
            picks, proofs, reason, restored = decide(
                stage["catalog"][1], mode, begin, notices, previous, channel.fetch
            )
            if mode == "resume":
                attempts = stage["commits"] = store_and_restart(
                    path, seq, previous[0], restored, fault
                )
                need(picks == attempts[-1][-1])
            requests[mode] = [v[1] for v in picks]
            stage["receipts"][mode] = [begin, proofs, reason, now()]
        scan(t, requests)
        elapsed = now() - at
        wait(at + DURATION)
        if sale:
            stage["end"] = event(s, "end")
        wait(at + DURATION + 1100)
        stage["after"] = cart(s)
        for job in jobs:
            job.result(timeout=3)
        jobs.clear()
        mirror.acknowledge(path, "demo", seq, stage["commits"][-1][-1])
        stage["pending"] = mirror.snapshot(path, "demo")[2]
        print(
            t,
            s,
            elapsed,
            stage["receipts"]["resume"][2],
            [k for k in MODES if requests[k]],
            flush=True,
        )
        if case == "smoke" and t == 2:
            break
    return data


def run(smoke=False):
    signature = sources()
    panels = {
        key + name: ("OfferWatch  /  " + key, "배송비 포함  " + cost + "원")
        for key in ALL
        for name, cost in (("exact", "100,000"), ("wrong", "100,001"))
    }
    db = lab.runtime.database

    @contextmanager
    def temp_tables(dest, location, exe, env):
        with (
            tempfile.TemporaryDirectory(
                dir=base.ROOT / "artifacts", prefix="catchup-tmp-"
            ) as d,
            db(dest, location, exe, dict(env, TMPDIR=d)) as password,
        ):
            yield password

    with (
        patch.object(lab.runtime, "database", temp_tables),
        patch.object(base, "PHP", PHP),
        patch.object(base, "ROUTE", ""),
        patch.object(base.woo, "ROLE", ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", dict.fromkeys(CATALOG, 111000)),
        patch.object(base, "SKU", ALL[1]),
        patch.object(base, "MODES", MODES),
        patch.object(base, "CASES", {"smoke" if smoke else "catchup": None}),
        patch.object(base, "trial", trial),
        patch.dict(wire.MIME, MIME),
        patch.object(base.display.Screen, "calibrate", calibrate),
        patch.dict(base.display.PANEL, panels),
    ):
        doc = base.run()
    need(signature == sources())
    return dict(doc, writer="catchup", sources=signature)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-catchup-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name)
