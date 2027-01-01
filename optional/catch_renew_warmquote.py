"""Only disposable lab sessions, no remote destinations."""

import http.client
import json
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_quotepulse as qp
from tools import offerwatch_renew_warmquote as codec

from . import catch_renew_quotepulse_plugin as plug
from . import catch_renew_quotepulse_screen as screen
from . import catch_renew_quotepulse_table as table
from .catch_renew_quotepulse_plugin import need

HOST = "127.0.0.1"
ROUTER = Path(__file__).with_suffix(".php")


@contextmanager
def shop(reverse, schedule=None):
    from .woo import runtime

    database = runtime.database
    captured = []

    @contextmanager
    def remember(dest, base, exe, env):
        with database(dest, base, exe, env) as secret:
            captured.append(
                (
                    dest,
                    env
                    | {
                        "OW_LAB": str(dest),
                        "OW_DB_PASS": secret,
                        "OW_SALT": secrets.token_hex(48),
                        "OW_LAB_KEY": secrets.token_hex(24),
                        "OW_REVERSE": "yes" if reverse else "no",
                    },
                )
            )
            yield secret

    common = (runtime.HERE / "turns_batch.php").read_text()
    bootstrap = common[
        common.index("define('ABSPATH'") : common.index("if (get_current_user_id()")
    ]
    with patch.object(runtime, "database", remember), plug.shop() as invoke:
        configured = invoke("configure", reverse)
        need(configured)
        if schedule is not None:
            schedule.update(configured)
        ((dest, env),) = captured
        doc = dest / "http"
        doc.mkdir(mode=0o700)
        router = dest / "router.php"
        router.write_bytes(ROUTER.read_bytes())
        (dest / "boot.php").write_text("<?php\n" + bootstrap)
        (dest / "cart.php").write_bytes((dest.parent / "cart.php").read_bytes())
        (dest / "signal.php").write_bytes(
            (plug.ROOT / "tools/offerwatch_renew_quotepulse_hook.php").read_bytes()
        )
        with socket.socket() as s:
            s.bind((HOST, 0))
            port = s.getsockname()[1]
        options = [
            "memory_limit=512M",
            "opcache.enable_cli=1",
            "opcache.file_update_protection=0",
            "opcache.memory_consumption=384",
            "opcache.max_accelerated_files=20000",
            "display_errors=stderr",
            "sendmail_path=/bin/false",
            "allow_url_fopen=0",
            "date.timezone=UTC",
        ]
        cmd = [
            *runtime.binaries()[-1],
            *(x for a in options for x in ("-d", a)),
            "-S",
            f"{HOST}:{port}",
            "-t",
            str(doc),
            str(router),
        ]
        with (dest / "stderr").open("w") as log:
            p = subprocess.Popen(
                cmd,
                cwd=doc,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
            )
            try:
                for _ in range(100):
                    need(p.poll() is None)
                    try:
                        with socket.create_connection((HOST, port), timeout=0.2):
                            break
                    except ConnectionRefusedError:
                        time.sleep(0.025)
                else:
                    raise ValueError("startup")

                def request(op, i, kind="json"):
                    writing = op in ("save", "join")
                    c = http.client.HTTPConnection(HOST, port, timeout=10)
                    start = time.monotonic_ns()
                    try:
                        c.request(
                            "POST" if writing else "GET",
                            f"/{op}/{kind}/{i}",
                            headers={
                                "X-OW-Lab": env["OW_LAB_KEY"],
                                "Connection": "close",
                            },
                        )
                        reply = c.getresponse()
                        body = reply.read(65537)
                        end = time.monotonic_ns()
                        if reply.status != 200 or not body:
                            tail = (dest / "stderr").read_text()[-1600:]
                            raise RuntimeError(
                                (
                                    op,
                                    i,
                                    reply.status,
                                    re.sub(
                                        r"[a-zA-Z0-9_\-]{25,}",
                                        "...",
                                        tail.replace(env["OW_DB_PASS"], ""),
                                    ),
                                )
                            )
                        need(
                            len(body) <= 65536
                            and int(reply.headers["X-OW-Instance"]) == p.pid
                        )
                        t = int(reply.headers["X-OW-Start"]) if writing else None
                        need(not writing or start <= t <= end)
                        return {
                            "body": body,
                            "start": start,
                            "end": end,
                            "onset": t,
                            "hits": int(reply.headers["X-OW-Hits"]),
                        }
                    finally:
                        c.close()

                yield request
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait()


METHODS = ("page", "split-html", "join-json", "split-json", "join-html")
WINDOW = 300
CAP = screen.CAP
PLAN = screen.PLAN
DATA = plug.OUT.with_name("catch-renew-warmquote.json")


def public(body, reverse):
    match = re.fullmatch(
        r"<main><div>(.+?)</div><div>(.+?)</div><p>(.*?)</p></main>",
        body.decode("utf8"),
    )
    need(match)
    a, b, surface = match.groups()
    if reverse:
        total = table.amount(surface, [a, b], enabled=True)
        need(total is not None)
        return total
    need(not surface and b == table.price_markup(97000))
    return table.single_html({"html": [a, b]})


CROSS = DATA.with_name("catch-renew-warmquote-cross.json")


def assign(reverse, batch, step):
    options = METHODS[1:]
    if reverse:
        options = options[::-1]
    shift = batch if batch < 4 else 7 - batch
    return options[(step - 1 + shift) % 4]


def series(run, browser, folder, reverse, group, tight):
    db = folder / group
    qp.init(db, qp.encode(screen.CONFIG))
    samples = []
    last = 0
    for i in range(1, len(PLAN) + 1):
        method = assign(reverse, int(group), i) if tight else group
        page = method == "page"
        kind = "html" if page else method.split("-")[1]
        joined = method.startswith("join")
        saved = run("join" if joined else "save", i, kind)
        t0 = saved["onset"]
        opened = screen.stamp() - (time.monotonic_ns() - t0) // 1000000
        deadline = opened + (100 if tight else WINDOW)
        with closing(qp.connect(db)) as conn:
            dirty = qp.apply(conn, qp.encode({"now": opened, "dirty": "rule"}))
            need(dirty["status"] == "refresh" and not dirty["inbox"])
            if joined:
                packet = saved
            else:
                need(saved["body"] == b"ok")
                packet = run("page" if page else "quote", i, kind)
            body = packet["body"]
            if page:
                total = public(body, reverse)
                # Use the same durable threshold check. The page supplies only the estimated total.
                at = screen.stamp()
                frame = screen.frame(
                    {"units": [96000, 97000]},
                    {
                        "lines": [[2, None, total - 97000], [1, None, 97000]],
                        "total": total,
                    },
                    i,
                    at,
                )
            else:
                frame = codec.extract(body, kind)
                total = frame["quote"]["basket_minor"]
            received = screen.stamp()
            decision = qp.apply(conn, qp.encode({"now": received, "frame": frame}))
            need(decision["status"] == ("baseline" if i == 1 else "confirmed"))
        candidate = (
            decision["inbox"]["local"]["basket_minor"] if decision["entered"] else None
        )
        need(candidate == (total if last > CAP >= total else None))
        last = total
        display = screen.paint(
            browser,
            {
                "order": ["agent"],
                "show": {"agent": candidate} if candidate else {},
                "closeAt": deadline,
            },
        )
        ack = time.monotonic_ns()
        check = run("check", i)
        time.sleep(
            max(0, (0.175 if tight else 0.375) - (time.monotonic_ns() - t0) / 1e9)
        )
        display.update(screen.paint(browser, {}))
        times = [
            (v - t0) // 1000
            for v in (
                saved["end"],
                packet["end"],
                ack,
                check["start"],
                check["end"],
                time.monotonic_ns(),
            )
        ]
        samples.append(
            {
                "us": times,
                "writeUs": (t0 - saved["start"]) // 1000,
                "hits": [saved["hits"], packet["hits"], check["hits"]],
                "body": body.decode(),
                "at": frame["at"],
                "received": received,
                "total": total,
                "candidate": candidate,
                "ref": json.loads(check["body"]),
                "deadline": deadline,
                "view": display,
            }
        )
    print(
        reverse,
        group,
        len(samples),
        sum(bool(r["view"]["seen"]) for r in samples),
        [r["us"][2] for r in samples if r["candidate"]],
        flush=True,
    )
    return samples


def collect(tight=False):
    shops = []
    with subprocess.Popen(
        ["node", str(screen.SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as browser:
        try:
            version = json.loads(browser.stdout.readline())
            for reverse in (False, True):
                with (
                    shop(reverse) as run,
                    tempfile.TemporaryDirectory(dir=plug.ROOT / "artifacts") as d,
                ):
                    # Warm each code path. No preparations are scored.
                    hits = [
                        run(op, 1, "html")["hits"]
                        for op in ("save", "join", "page", "quote", "check", "save")
                    ]
                    need(hits[0] >= 0 and hits[-1] > hits[0])
                    methods = (
                        tuple(map(str, range(8)))
                        if tight
                        else METHODS[::-1]
                        if reverse
                        else METHODS
                    )
                    rows = {
                        m: series(run, browser, Path(d), reverse, m, tight)
                        for m in methods
                    }
                    shops.append(
                        {
                            "table": reverse,
                            "warmup": hits,
                            "order": methods,
                            "rows": rows,
                        }
                    )
        finally:
            browser.stdin.close()
            need(browser.wait(timeout=15) == 0)
    return {
        "browser": version,
        "plan": PLAN,
        "cap": CAP,
        "window": 100 if tight else WINDOW,
        "plugin": plug.ZIP,
        "router": plug.sha(ROUTER.read_bytes()),
        "display": plug.sha(screen.SCRIPT.read_bytes()),
        "shops": shops,
    }


PIN = "3ed0f1bd210cd21ce4d5d0e6be38041335661f0586f78e37be2ade66a4a9010d"
PIN2 = "b94d587b863f16ac00fea75f718c2a1d962bebb26b031aad3d3b9e0edd081e71"


def frozen(tight=False):
    raw = (CROSS if tight else DATA).read_bytes()
    need(plug.sha(raw) == (PIN2 if tight else PIN))
    return json.loads(raw)


def score(data, tight=False):
    from collections import Counter, defaultdict
    from statistics import median

    need(
        data["cap"] == CAP
        and data["plan"] == PLAN
        and data["window"] == (100 if tight else 300)
    )
    need(
        data["router"] == plug.sha(ROUTER.read_bytes())
        and data["display"] == plug.sha(screen.SCRIPT.read_bytes())
    )
    need(
        data["plugin"] == plug.ZIP
        and [s["table"] for s in data["shops"]] == [False, True]
    )
    stats = defaultdict(Counter)
    timings = defaultdict(list)
    pairs = defaultdict(dict)
    for shopdata in data["shops"]:
        reverse = shopdata["table"]
        need(shopdata["warmup"][-1] > shopdata["warmup"][0] >= 0)
        groups = (
            tuple(map(str, range(8)))
            if tight
            else METHODS[::-1]
            if reverse
            else METHODS
        )
        need(list(groups) == shopdata["order"] and set(groups) == set(shopdata["rows"]))
        for group in groups:
            last = prior = 0
            for i, (pct, s) in enumerate(
                zip(PLAN, shopdata["rows"][group], strict=True), 1
            ):
                method = assign(reverse, int(group), i) if tight else group
                counter = stats[method]
                body = s["body"].encode()
                if method == "page":
                    total = public(body, reverse)
                else:
                    f = codec.extract(body, method.split("-")[1])
                    need(
                        f["rev"] == i
                        and f["at"] == s["at"]
                        and f["until"] == f["at"] + 60000
                    )
                    need(f == codec.extract(codec.markup(f), "html"))
                    total = f["quote"]["basket_minor"]
                truth = 289000 - 1920 * max(0, pct)
                need(truth == s["ref"]["total"] and total == s["total"])
                need(s["candidate"] == (total if last > CAP >= total else None))
                need(0 < s["at"] <= s["received"] <= s["view"]["stamp"])
                write, packet, ack, start, done, post = s["us"]
                need(
                    0 <= write <= packet <= ack <= start <= done <= post
                    and post > data["window"] * 1000
                )
                need(s["hits"][0] <= s["hits"][1] < s["hits"][2])
                view = s["view"]
                need(view["foreground"] == "visible")
                value = view["seen"].get("agent")
                need(value is None or value == s["candidate"])
                due = prior > CAP >= truth
                last, prior = total, truth
                success = due and value == truth and ack < data["window"] * 1000
                counter["responses"] += 1
                counter["bodyBytes"] += len(body)
                counter["mismatch"] += truth != total
                counter["due"] += due
                counter["hit"] += success
                counter["false"] += value is not None and (not due or value != truth)
                counter["late"] += value is not None and ack >= data["window"] * 1000
                counter["residual"] += bool(view["after"])
                for threshold in (100, 150, 200, 300):
                    if threshold <= data["window"]:
                        counter[f"hit{threshold}"] += success and ack < threshold * 1000
                        counter[f"fromRequest{threshold}"] += (
                            success and ack + s["writeUs"] < threshold * 1000
                        )
                if due:
                    timings[method].append((ack, ack + s["writeUs"]))
                    if method != "page":
                        category, fmt = method.split("-")
                        key = (category, reverse, int(group) // 4 if tight else 0, i)
                        need(fmt not in pairs[key])
                        pairs[key][fmt] = bool(success)
    paired = defaultdict(Counter)
    for (group, *_), r in pairs.items():
        need(set(r) == {"html", "json"})
        paired[group][
            ("both", "json", "html", "neither")[
                2 * int(not r["json"]) + int(not r["html"])
            ]
        ] += 1
    for method, values in timings.items():
        stats[method]["medianUs"] = median(a for a, _ in values)
        stats[method]["fromRequestMedianUs"] = median(b for _, b in values)
    return {
        "methods": {k: dict(v) for k, v in stats.items()},
        "paired": {k: dict(v) for k, v in paired.items()},
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--cross"]:
        need(not CROSS.exists())
        raw = qp.encode(collect(True))
        with CROSS.open("xb") as f:
            f.write(raw)
        print(plug.sha(raw))
    elif sys.argv[1:] == ["--record"]:
        need(not DATA.exists())
        raw = qp.encode(collect())
        with DATA.open("xb") as f:
            f.write(raw)
        print(plug.sha(raw))

    elif sys.argv[1:] in (["--live"], ["--live-cross"]):
        tight = sys.argv[1:] == ["--live-cross"]
        print(score(collect(tight), tight))
    elif not sys.argv[1:]:
        print(json.dumps([score(frozen(t), t) for t in (False, True)]))
    else:
        sys.exit("unknown mode")
