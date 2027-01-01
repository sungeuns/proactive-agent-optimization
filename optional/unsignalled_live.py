"""Six independent ZIP processes on a fixed clock against a local Korean Woo store."""

import argparse
import itertools
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pilot.display import grade
from tools import clock_kit
from tools import store_clock as c
from tools.sale_times import require

from . import native_display as x
from . import unsignalled_woo as woo
from .activation_live import observe
from .native_trials import check_drift
from .pin_live import tls
from .revisit_live import digest, wait
from .woo.screen import decode, encode

ROOT = x.ROOT
OUT = ROOT / "results/unsignalled-live.json"
DELAYED = OUT.with_name("unsignalled-lag.json")
FOLLOWUP = {
    f"{mode}-{period}-{lag}": (mode, period, lag)
    for mode in ("plain", "line")
    for period in (7, 30)
    for lag in (0, 30)
}
ARMS = ("plain", "schema", "line", "template", "ample", "unit")
CHANGES = (0, 10, 24, 68, 88, 103, 122, 167)
STEPS = woo.PHASES + ("close",)
PRODUCT = [11, "LEAD-B", 100000]
INTERVAL = 7
COUNT = 26
now = c.millis


def content(kind, unit, rate, fee):
    base = (
        f"<!doctype html><html lang='ko'><meta charset='utf-8'><title>LEAD-B</title>"
        f"<body><h1>LEAD-B</h1><p>판매가 {unit:,}원</p><p>배송비 {rate:,}원 · 100,000원 이상 무료</p>"
    )
    extra = f"<p>포장비 {fee:,}원</p>" if fee else ""
    if not fee and kind in ("schema", "line"):
        extra = c.snippet(PRODUCT[1], unit, 0 if unit >= 100000 else rate, kind)
    return (base + extra + "</body></html>").encode()


def policy(arm, epoch, profiles=None):
    if profiles is not None:
        mode, period, lag, method, seconds = profiles[arm]
        require(mode in ("schema", "line") and lag in (0, 7, 30) and period in (7, 30))
        suffix = {0: "", 7: "-short", 30: "-lag"}[lag]
        return policy(mode, epoch) | {
            "interval": period,
            "path": f"/product/{mode}{suffix}/",
            "method": method,
            "until": epoch // 1000 + seconds,
        }
    if arm in FOLLOWUP:
        mode, period, lag = FOLLOWUP[arm]
        return policy(mode, epoch) | {
            "interval": period,
            "path": f"/product/{mode}{'-lag' if lag else ''}/",
        }
    page = arm if arm in ("schema", "line") else "plain"
    return {
        "origin": c.LAB,
        "until": epoch // 1000 + 300,
        "path": f"/product/{page}/",
        "item": PRODUCT,
        "postal": "04524",
        "method": arm if arm in ("template", "unit") else "auto",
        "budget": 10 if arm == "ample" else 4,
        "interval": INTERVAL,
    }


@contextmanager
def server(folder, shop, *, pages=None):
    ctx, _ = tls(folder)
    state = []
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            require(
                self.headers["Host"] == "offerwatch.invalid"
                and not any(
                    k in self.headers
                    for k in ("Cookie", "Authorization", "Referer", "Origin")
                )
            )
            media = "application/json"
            code = 200
            key = None
            if self.path.startswith(c.API + "cart"):
                size = int(self.headers.get("Content-Length", "0"))
                require(size < 1024)
                body = json.loads(self.rfile.read(size)) if size else None
                code, key, data = shop(
                    (
                        "rest",
                        self.command,
                        self.path,
                        self.headers.get("Cart-Token"),
                        body,
                    )
                )
                raw = c.compact(data)
            elif pages is not None:
                require(self.command == "GET" and "Cart-Token" not in self.headers)
                raw = pages(self.path)
                media = "text/html"
            else:
                require(self.command == "GET" and "Cart-Token" not in self.headers)
                with lock:
                    delay = (
                        30000
                        if self.path.endswith("-lag/")
                        else 7000
                        if self.path.endswith("-short/")
                        else 0
                    )
                    cutoff = now() - delay
                    versions = [v for at, v in state if at <= cutoff]
                    raw = (versions[-1] if versions else state[0][1])[
                        self.path.replace("-lag/", "/").replace("-short/", "/")
                    ]
                if self.path.startswith("/product/"):
                    media = "text/html"
            self.send_response(code)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if key:
                self.send_header("Cart-Token", key)
            self.end_headers()
            self.wfile.write(raw)

        do_POST = do_GET

    def change(name):
        began = now()
        snap = shop(name)
        confirmed = now()
        row = shop("detail:11")
        item = snap["items"]["11"]
        require(int(row["prices"]["price"]) == item["unit"])
        files = {
            f"/product/{kind}/": content(
                kind,
                int(row["prices"]["price"]),
                snap["cost"],
                2200 if name == "fee" else 0,
            )
            for kind in ("plain", "schema", "line")
        }
        files[c.API + "products/11"] = c.compact(row)
        with lock:
            published = now()
            state.append((published, files))
        return {
            "phase": name,
            "began": began,
            "confirmed": confirmed,
            "published": published,
            "actual": item,
            "rate": snap["cost"],
            "unit": int(row["prices"]["price"]),
            "digests": {k: [digest(v), len(v)] for k, v in files.items()},
        }

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        site.socket = ctx.wrap_socket(site.socket, server_side=True)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            yield change, [str(site.server_port), str(folder / "cert.pem")]
        finally:
            site.shutdown()
            thread.join(5)


def invoke(folder, arm, cmd, config=None):
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                clock_kit.ZIP,
                cmd,
                folder / arm,
                *(["--guest-cart", "--twice"] if config else []),
            ],
            input=c.compact(config),
            cwd=folder,
            timeout=8,
        )
    )


def lane(folder, arm, network, screen, epoch, profiles=None, *, attempts=None):
    if attempts is None:
        attempts = 6 if policy(arm, epoch, profiles)["interval"] == 30 else COUNT
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            clock_kit.ZIP,
            "follow",
            folder / arm,
            "--count",
            str(attempts),
            "--begin-ms",
            str(epoch),
            "--lab",
            *network,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=folder,
    ) as proc:
        logs = []
        for line in proc.stdout:
            reply = json.loads(line)
            log = {"reply": reply, "received": now()}
            for alert in reply["alerts"]:
                require(now() < alert["expires"] and alert["sku"] == PRODUCT[1])
                x.PANEL["clock_" + arm] = (
                    "OfferWatch  /  " + alert["sku"],
                    f"배송비 포함  {alert['total']:,}원",
                )
                log["sent"] = now()
                screen.send("clock_" + arm, timeout=650)
                log["accepted"] = now()
            logs.append(log)
            if reply["state"] == "checked":
                print(arm, len(logs), reply["values"], len(reply["alerts"]), flush=True)
        status = proc.wait(timeout=10)
        return {"status": status, "ticks": logs}


def measure(*, lag=False, profiles=None, capture=None):
    arms = tuple(profiles) if profiles else tuple(FOLLOWUP) if lag else ARMS
    require(clock_kit.package() == clock_kit.ZIP.read_bytes())
    x.PANEL["clock_exact"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,000원")
    x.PANEL["clock_wrong"] = ("OfferWatch  /  LEAD-B", "배송비 포함  100,001원")
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        shop = stack.enter_context(woo.fixture())
        change, network = stack.enter_context(server(folder, shop))
        screens = [stack.enter_context(x.desktop()) for _ in arms]
        pool = stack.enter_context(ThreadPoolExecutor(len(arms) + 2))
        list(pool.map(lambda screen: screen.calibrate(prefix="clock_"), screens))
        initial = change("before")
        origin = now() + 2600
        log = {
            "program": digest(clock_kit.ZIP.read_bytes()),
            "origin": origin,
            "changes": [initial],
            "calibration": [
                {v: k for k, v in screen.templates.items()} for screen in screens
            ],
        }
        log["starts"] = {
            a: invoke(folder, a, "start", policy(a, origin, profiles)) for a in arms
        }
        signals = [[] for _ in screens]

        def watch():
            epoch, mono = now(), x.ms()
            while now() < origin + 179000:
                observe(screens, signals, origin)
                time.sleep(0.021)
            check_drift(epoch, mono)

        worker = pool.submit(watch)
        tasks = {
            a: pool.submit(lane, folder, a, network, s, origin, profiles)
            for a, s in zip(arms, screens, strict=True)
        }
        for name, offset in zip(STEPS[1:], CHANGES[1:], strict=True):
            wait(origin + offset * 1000)
            step = change(name)
            print(name, step["actual"]["total"], step["published"] - origin, flush=True)
            log["changes"].append(step)
        log["lanes"] = {a: t.result(timeout=35) for a, t in tasks.items()}
        worker.result(timeout=30)
        log["screens"] = [encode(t) for t in signals]
        log["stops"] = {a: invoke(folder, a, "stop") for a in arms}
    log["orders"] = 0
    (
        capture
        or ROOT / ("artifacts/clock-lag.json" if lag else "artifacts/clock-latest.json")
    ).write_bytes(c.compact(log) + b"\n")
    return log


def check_changes(data, *, legacy=None):
    archive = json.loads(woo.REPORT.read_bytes())["phases"]
    epoch = data["origin"]
    # Keep the pre-reconciliation experiment bound to its original executable.
    original = "4d6b3e6047537a312a7346d93de52e6faefbc9aeb98c208d0e8bc23fb43d3bb5"
    require(
        data["orders"] == 0
        and data["program"] in {legacy or original, digest(clock_kit.package())}
    )
    require(len(data["changes"]) == len(STEPS))
    last = 0
    price_digests = {}
    for n, (s, phase) in enumerate(zip(data["changes"], STEPS, strict=True)):
        require(
            last < s["began"] <= s["confirmed"] <= s["published"]
            and s["phase"] == phase
        )
        if n:
            require(0 <= s["began"] - epoch - CHANGES[n] * 1000 < 500)
        else:
            require(s["published"] < epoch)
        last = s["published"]
        row = s["actual"]
        require(
            s["unit"] == row["unit"]
            and row == archive[phase]["checks"]["11"]["three_step"]
        )
        require(s["rate"] == (2500 if n in (2, 3, 6) else 4000))
        for mode in ("plain", "schema", "line"):
            raw = content(mode, s["unit"], s["rate"], row["fee"])
            require(s["digests"][f"/product/{mode}/"] == [digest(raw), len(raw)])
        marker, size = s["digests"][c.API + "products/11"]
        require(len(marker) == 64 and size > 0)
        price_digests.setdefault(s["unit"], [marker, size])
        require(price_digests[s["unit"]] == [marker, size])


def decision(mode, page, seen, old_digest, marker):
    if seen is None:
        return True
    if mode in ("plain", "ample", "unit") or (page == 3 and mode != "template"):
        return marker != old_digest
    return (page in (2, 6)) != (seen in (2, 6))


def requests(arm, data, profiles=None):
    origin = data["origin"]
    grant = policy(arm, origin, profiles)
    lane = data["lanes"][arm]
    require(
        data["starts"][arm] == {"active": True, "limit": 2}
        and data["stops"][arm] == {"stopped": True}
    )
    mode, period, lag = FOLLOWUP.get(arm, (arm, INTERVAL, 0))
    if profiles:
        mode, period, lag, method, seconds = profiles[arm]
        require(
            grant["method"] == method and grant["until"] == origin // 1000 + seconds
        )
    contested = None
    count = 6 if period == 30 else COUNT
    require(lane["status"] == 0 and 1 <= len(lane["ticks"]) <= count)
    old_digest = None
    spent = 0
    seen = None
    issued = []
    durations = []
    sizes = [0, 0]
    gets = 0
    last = 0
    finished = False
    for j, entry in enumerate(lane["ticks"]):
        r = entry["reply"]
        require(not finished and last <= r["at"] <= r["finished"] <= entry["received"])
        require(0 <= r["at"] - origin - j * period * 1000 < 1000)
        last = entry["received"]
        if spent == grant["budget"] or len(issued) == 2:
            require(r["state"] == "done" and not r["alerts"] and "traffic" not in r)
            finished = True
            continue
        network = r["traffic"]
        get = network[0]
        page = max(
            i
            for i, s in enumerate(data["changes"])
            if not i or s["published"] + lag * 1000 <= get[0]
        )
        stage = max(
            i for i, s in enumerate(data["changes"]) if s["confirmed"] <= get[0]
        )
        s = data["changes"][stage]
        ref = s["actual"]
        until = data["changes"][stage + 1]["began"] if stage < 7 else origin + 179000
        require(get[1] < until)
        name = c.API + "products/11" if arm == "unit" else grant["path"]
        marker = data["changes"][page]["digests"][
            name.replace("-lag/", "/").replace("-short/", "/")
        ]
        require([r["digest"], get[3]] == marker)
        source = (
            mode
            if mode in ("unit", "template")
            else mode
            if mode in ("schema", "line") and page != 3
            else "text"
        )
        require(r["source"] == source)
        check = decision(mode, page, seen, old_digest, marker)
        require(r["finished"] < grant["until"] * 1000)
        if grant["method"] == "last" and seen is not None and seen not in (2, 6):
            check |= r["at"] + period * 1000 >= grant["until"] * 1000
        if grant["method"] == "reconcile":
            advertised = data["changes"][page]["actual"]["total"] if page != 3 else None
            check |= (
                contested is not None
                and advertised is not None
                and contested != advertised
            )
            if check:
                contested = advertised if advertised != ref["total"] else None
        old_digest = marker
        require([t[2] for t in network] == ([200, 200, 200, 201] if check else [200]))
        t = r["at"]
        for index, (sent, received, _, length) in enumerate(network):
            require(t <= sent <= received <= r["finished"] and 0 < length <= c.LIMIT)
            sizes[int(index != 0)] += length
            t = received
        gets += 1
        want = False
        if check:
            require(r["state"] == "checked" and t < until)
            require(
                r["values"] == [ref[k] for k in ("unit", "shipping", "fee", "total")]
            )
            spent += 1
            want = seen is not None and seen not in (2, 6) and stage in (2, 6)
            seen = stage
            durations.append(network[-1][1] - network[1][0])
        else:
            require(r["state"] == "skip" and "values" not in r)
        require(r["spent"] == spent and len(r["alerts"]) == int(want))
        if want:
            (alert,) = r["alerts"]
            require(
                t <= alert["checked"] <= r["finished"]
                and alert["checked"]
                < alert["expires"]
                <= min(t + 30000, grant["until"] * 1000)
            )
            require(
                [alert["id"], alert["sku"], alert["total"]] == PRODUCT
                and alert["number"] == len(issued) + 1
            )
            require(
                entry["received"]
                <= entry["sent"]
                <= entry["accepted"]
                < alert["expires"]
            )
            issued.append(entry["sent"])
        else:
            require("sent" not in entry and "accepted" not in entry)
    require(finished or len(lane["ticks"]) == count)
    return {
        "gets": gets,
        "quotes": spent,
        "public_bytes": sizes[0],
        "cart_bytes": sizes[1],
        "requests": gets + 3 * spent,
        "sent": issued,
        "times": durations,
    }


def frames(data, idx, sent):
    origin = data["origin"]
    templates = data["calibration"][idx]
    require(
        set(templates) == {"blank", "exact", "wrong"}
        and len(set(templates.values())) == 3
        and all(len(h) == 64 for h in templates.values())
    )
    trace = decode(data["screens"][idx])
    require(trace[0][0] < 0 and trace[-1][0] > 178500)
    best = [None, None]
    flags = []
    for j, i in enumerate((2, 6)):
        left = data["changes"][i]["confirmed"] - origin
        right = data["changes"][i + 1]["began"] - origin
        sample = [v for v in trace if left - 120 <= v[0] <= right + 120]
        score = grade(samples=sample, start=left, end=right, eligible=True, max_gap=100)
        flags.extend(score["flags"])
        if score["outcome"] == "hit" and not score["flags"] and score["coverage"]:
            stamp = score["brackets"][0]["by"]
            require(any(left <= t - origin <= stamp for t in sent))
            best[j] = [stamp - left, right - stamp]
    quiet = []
    all_t = [v[0] for v in trace]
    require(all(a < b for a, b in itertools.pairwise(all_t)))
    if any(b - a > 100 for a, b in itertools.pairwise(all_t)):
        flags.append("gap")
    for tick, value in trace:
        if value == "unknown":
            flags.append("unknown_pixels")
        if value == "wrong":
            flags.append("incorrect")
        if not any(
            data["changes"][i]["confirmed"]
            <= tick + origin
            < data["changes"][i + 1]["began"]
            for i in (2, 6)
        ):
            quiet.append(value)
    if any(v in ("wrong", "exact") for v in quiet):
        flags.append("outside")
    return {
        "display": best,
        "hits": sum(v is not None for v in best),
        "flags": sorted(set(flags)),
        "max_gap": max(b - a for a, b in itertools.pairwise(all_t)),
    }


def verify(data, *, lag=False):
    check_changes(data)
    arms = tuple(FOLLOWUP) if lag else ARMS
    require(set(data["lanes"]) == set(arms) and len(data["screens"]) == len(arms))
    result = {}
    for idx, a in enumerate(arms):
        row = requests(a, data)
        result[a] = row | frames(data, idx, row["sent"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--lag", action="store_true")
    args = parser.parse_args()
    target = DELAYED if args.lag else OUT
    if args.measure:
        info = measure(lag=args.lag)
        print([(a, r["status"], len(r["ticks"])) for a, r in info["lanes"].items()])
    else:
        info = json.loads(target.read_bytes())
    summary = verify(info, lag=args.lag)
    if args.measure:
        target.write_bytes(c.compact(info) + b"\n")
    print(json.dumps(summary, indent=1))
