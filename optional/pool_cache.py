"""Local NGINX burst experiment. The default audit needs neither nginx nor a network."""

import argparse
import asyncio
import json
import re
import socket
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/pool-cache.json"
HOST = "127.0.0.1"
MODES = ("off", "long", "second", "open", "lock", "split", "warm")
FOLLOW = ("lock", "wait100", "wait200", "warm", "late")
ORIGINS = (40, 160)
FORMATS = ("html", "markup")
DURATIONS = (350, 1800)
CLIENTS = 100
GAP = 2400
NORMAL, SALE = 150000, 100000
LIMIT = SALE + CLIENTS - 1


def check(ok):
    if not ok:
        raise ValueError("Inconsistent pool cache measurement")


def render(kind, price):
    body = f'<article data-sku="OW-42"><b>{price}</b> KRW</article>'
    if kind == "markup":
        item = {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": "OW-42",
            "name": "Queen",
            "offers": {"@type": "Offer", "priceCurrency": "KRW", "price": price},
        }
        body += '<script type="application/ld+json">' + json.dumps(item) + "</script>"
    return body.encode()


def parse(kind, body):
    p = int(re.search(rb"<b>([0-9]+)</b>", body)[1])
    check(p in (NORMAL, SALE) and body == render(kind, p))
    return p


def config(front, back, follow=False):
    locations = []
    for mode in FOLLOW if follow else MODES:
        cache = "off" if mode == "off" else "products"
        lock = "off" if mode in ("off", "open") else "on"
        timeout = (
            f"proxy_cache_lock_timeout {mode[4:]}ms;" if mode.startswith("wait") else ""
        )
        locations.append(f"""
        location /{mode}/ {{
            proxy_pass_request_headers off;
            proxy_cache {cache};
            proxy_cache_lock {lock};
            {timeout}
            add_header X-Cache $upstream_cache_status;
            proxy_pass http://{HOST}:{back};
        }}""")
    return f"""daemon off;
master_process off;
error_log stderr warn;
pid nginx.pid;
events {{ worker_connections 4096; }}
http {{
    access_log off;
    client_body_temp_path client;
    scgi_temp_path scgi;
    uwsgi_temp_path uwsgi;
    fastcgi_temp_path fastcgi;
    proxy_temp_path proxy;
    proxy_cache_path cache keys_zone=products:4m use_temp_path=off;
    server {{
        listen {HOST}:{front} backlog=2048;
        location = /ready {{ return 200 'ready'; }}
        location = /quote {{
            proxy_cache off;
            proxy_pass_request_headers off;
            proxy_set_header Cookie $http_cookie;
            proxy_pass http://{HOST}:{back};
        }}
        {"".join(locations)}
        location / {{ return 404; }}
    }}
}}"""


def endpoint(server):
    return server.getsockname()[1]


def request_url(mode, kind, run, phase, i):
    address = f"/{mode}/{kind}/{run}/OW-42"
    if mode in FOLLOW or mode in ("open", "split"):
        address += f"?rev={phase}"
    if mode == "split":
        address += f"&visit={i}"
    return address


async def fetch(port, path, customer=None):
    reader, writer = await asyncio.open_connection(HOST, port)
    try:
        extra = "" if customer is None else f"Cookie: synthetic={customer}\r\n"
        req = f"GET {path} HTTP/1.1\r\nHost: {HOST}\r\n{extra}Connection: close\r\n\r\n"
        writer.write(req.encode())
        header = await reader.readuntil(b"\r\n\r\n")
        check(header.startswith(b"HTTP/1.1 200 "))
        match = re.search(rb"X-Cache: ([A-Z]+)\r\n", header)
        size = int(re.search(rb"Content-Length: (\d+)", header)[1])
        return await reader.readexactly(size), match[1].decode() if match else "OFF"
    finally:
        writer.close()


class Store:
    def __init__(self):
        self.start = self.end = 0
        self.counts = Counter()
        self.origin_ms = 40
        self.errors = []

    def price(self):
        return SALE if self.start <= monotonic() < self.end else NORMAL

    async def serve(self, reader, writer):
        try:
            req = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 4)
            path = req.split(b" ")[1].decode()
            if path == "/quote":
                cookie = re.search(rb"Cookie: synthetic=(\d+)\r\n", req)
                user = int(cookie[1])
                check(0 <= user < CLIENTS * 2)
                kind = FORMATS[user // CLIENTS]
                self.counts[kind, "private"] += 1
                await asyncio.sleep(0.020)
                price = self.price()
                body = json.dumps([user, price, price + user % CLIENTS]).encode()
                policy = "private, no-store"
                mime = "application/json"
            else:
                _, mode, kind, _, _ = path.split("/")
                check(
                    b"Cookie:" not in req and mode in MODES + FOLLOW and kind in FORMATS
                )
                self.counts[kind, "public"] += 1
                await asyncio.sleep(self.origin_ms / 1000)
                body = render(kind, self.price())
                policy = "public, max-age=" + ("1" if mode == "second" else "30")
                mime = "text/html"
            reply = (
                "HTTP/1.1 200 OK\r\n"
                f"Content-Length: {len(body)}\r\nContent-Type: {mime}\r\n"
                f"Cache-Control: {policy}\r\nConnection: close\r\n\r\n"
            )
            writer.write(reply.encode() + body)
            await writer.drain()
        except (
            OSError,
            ValueError,
            TypeError,
            IndexError,
            asyncio.IncompleteReadError,
        ) as e:
            self.errors.append(repr(e))
        finally:
            writer.close()


def admit(body, uid, at_ms, duration):
    user, price, total = json.loads(body)
    check(user == uid and price in (SALE, NORMAL) and total == price + uid % CLIENTS)
    return total <= LIMIT and 0 <= at_ms < duration


def p95(values):
    return sorted(values)[(len(values) * 95 - 1) // 100]


async def burst(port, store, mode, run, phase, duration, begin, kind):
    def elapsed():
        return int((monotonic() - begin) * 1000)

    async def public(i):
        raw, state = await fetch(port, request_url(mode, kind, run, phase, i))
        return parse(kind, raw), state

    if mode == "late":
        await asyncio.sleep(0.250)
    if mode in ("warm", "late"):
        price, state = await public(0)
        check(state == "MISS")
        if mode != "late":
            check(price == (SALE if phase == 1 else NORMAL))
    first = elapsed()

    async def client(i):
        price, state = await public(i)
        read_ms = elapsed()
        accepted = False
        quoted = 0
        if price == SALE:
            uid = i + CLIENTS * FORMATS.index(kind)
            body, quote_state = await fetch(port, "/quote", uid)
            check(quote_state == "OFF")
            received = elapsed()
            quoted = json.loads(body)[1]
            accepted = admit(body, uid, received if phase == 1 else -1, duration)
        else:
            received = read_ms
        return price, state, read_ms, received, accepted, quoted

    rows = await asyncio.gather(*(client(i) for i in range(CLIENTS)))
    return {
        "format": kind,
        "phase": phase,
        "public": store.counts[kind, "public"],
        "private": store.counts[kind, "private"],
        "states": dict(Counter(r[1] for r in rows)),
        "observations": [
            " ".join(map(str, (*e, n)))
            for e, n in sorted(
                Counter((r[0], r[1], r[2], r[3], r[5]) for r in rows).items()
            )
        ],
        "sale_reads": sum(r[0] == SALE for r in rows),
        "accepted": sum(r[4] for r in rows),
        "first_ms": first,
        "read_p95_ms": p95([r[2] for r in rows]),
        "finish_p95_ms": p95([r[3] for r in rows]),
        "finish_max_ms": max(r[3] for r in rows),
        "finished_in_window": sum(phase == 1 and r[3] < duration for r in rows),
    }


async def study(port, store):
    data = []
    for rep in (0, 1):
        for duration in DURATIONS if rep == 0 else DURATIONS[::-1]:
            for mode in MODES if rep == 0 else MODES[::-1]:
                run = len(data)
                trial = {"mode": mode, "rep": rep, "duration": duration, "rows": []}
                start = monotonic() + 0.01
                store.start = start + GAP / 1000
                store.end = store.start + duration / 1000
                for phase in range(3):
                    store.counts.clear()
                    begin = start + phase * GAP / 1000
                    await asyncio.sleep(max(0.0, begin - monotonic()))
                    rows = await asyncio.gather(
                        *(
                            burst(port, store, mode, run, phase, duration, begin, f)
                            for f in (FORMATS if rep == 0 else FORMATS[::-1])
                        )
                    )
                    check(
                        not store.errors and max(r["finish_max_ms"] for r in rows) < GAP
                    )
                    trial["rows"].extend(rows)
                print(
                    duration,
                    mode,
                    [
                        (r["public"], r["accepted"], r["finish_p95_ms"])
                        for r in trial["rows"]
                    ],
                    flush=True,
                )
                data.append(trial)
    return data


async def sensitivity(port, store):
    data = []
    for rep in (0, 1):
        for latency in ORIGINS if rep == 0 else ORIGINS[::-1]:
            store.origin_ms = latency
            for mode in FOLLOW if rep == 0 else FOLLOW[::-1]:
                store.counts.clear()
                store.start = monotonic()
                store.end = store.start + DURATIONS[0] / 1000
                rows = await asyncio.gather(
                    *(
                        burst(
                            port,
                            store,
                            mode,
                            len(data),
                            1,
                            DURATIONS[0],
                            store.start,
                            f,
                        )
                        for f in (FORMATS if rep == 0 else FORMATS[::-1])
                    )
                )
                check(not store.errors)
                print(
                    latency,
                    mode,
                    [
                        (r["public"], r["private"], r["accepted"], r["finish_p95_ms"])
                        for r in rows
                    ],
                    flush=True,
                )
                data.append(
                    {
                        "mode": mode,
                        "rep": rep,
                        "origin_ms": latency,
                        "duration": DURATIONS[0],
                        "rows": rows,
                    }
                )
    return data


async def measure(binary, follow):
    store = Store()
    version = await asyncio.to_thread(
        subprocess.run, [binary, "-v"], capture_output=True, text=True, check=True
    )
    with TemporaryDirectory(prefix="offerwatch-cache-") as temp:
        server = await asyncio.start_server(store.serve, HOST, 0, backlog=2048)
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            front = endpoint(sock)
        Path(temp, "lab.conf").write_text(
            config(front, endpoint(server.sockets[0]), follow)
        )
        args = [binary, "-p", temp + "/", "-e", "stderr", "-c", "lab.conf"]
        async with server:
            proc = await asyncio.create_subprocess_exec(*args)
            try:
                for _ in range(100):
                    check(proc.returncode is None)
                    try:
                        check((await fetch(front, "/ready"))[0] == b"ready")
                        break
                    except ConnectionRefusedError:
                        await asyncio.sleep(0.02)
                else:
                    raise RuntimeError("NGINX did not start")
                runner = sensitivity if follow else study
                trials = await asyncio.wait_for(runner(front, store), 240)
                check(not store.errors)
                return {"engine": version.stderr.strip(), "trials": trials}
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=4)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()


def audit_burst(row, mode, duration):
    phase = row["phase"]
    check(phase in range(3) and row["format"] in FORMATS)
    states = Counter()
    accepted = timely = sold = late_sale = 0
    reads, finishes = [], []
    for entry in row["observations"]:
        price, state, read, finish, quoted, n = entry.split()
        price, read, finish, quoted, n = map(int, (price, read, finish, quoted, n))
        check(0 < n <= CLIENTS and price in (NORMAL, SALE))
        check(state in (("OFF",) if mode == "off" else ("MISS", "HIT", "EXPIRED")))
        check(0 <= row["first_ms"] <= read <= finish < GAP)
        check(
            (price == SALE and quoted in (NORMAL, SALE))
            or (price == NORMAL and not quoted and read == finish)
        )
        check(phase == 1 or quoted != SALE)
        if phase == 1 and finish < duration:
            timely += n
            if quoted == SALE:
                accepted += n
        if price == SALE:
            sold += n
            if phase != 1 or read >= duration:
                late_sale += n
        states[state] += n
        reads.extend([read] * n)
        finishes.extend([finish] * n)
    check(len(reads) == CLIENTS and states == row["states"])
    check(sold == row["sale_reads"] == row["private"])
    check(row["public"] == CLIENTS - states["HIT"] + int(mode in ("warm", "late")))
    check(row["accepted"] == accepted and row["finished_in_window"] == timely)
    check(row["finish_max_ms"] == max(finishes) and p95(reads) == row["read_p95_ms"])
    check(p95(finishes) == row["finish_p95_ms"])
    return late_sale


def verify(data):
    check(data["engine"].startswith("nginx version: nginx/"))
    trials = data["trials"]
    expected = {(r, d, m) for r in range(2) for d in DURATIONS for m in MODES}
    check(len(trials) == len(expected))
    late_sale = 0
    for trial in trials:
        key = trial["rep"], trial["duration"], trial["mode"]
        check(key in expected)
        expected.remove(key)
        rows = trial["rows"]
        check(
            len(rows) == 6
            and {(r["format"], r["phase"]) for r in rows}
            == {(f, p) for f in FORMATS for p in range(3)}
        )
        for row in rows:
            late_sale += audit_burst(row, key[2], key[1])
    return late_sale


def verify_follow(data):
    check(data["engine"].startswith("nginx version: nginx/"))
    expected = {(r, ms, mode) for r in (0, 1) for ms in ORIGINS for mode in FOLLOW}
    late = 0
    for trial in data["trials"]:
        key = trial["rep"], trial["origin_ms"], trial["mode"]
        check(key in expected and trial["duration"] == DURATIONS[0])
        expected.remove(key)
        rows = trial["rows"]
        check(len(rows) == 2 and {r["format"] for r in rows} == set(FORMATS))
        for row in rows:
            check(row["phase"] == 1)
            late += audit_burst(row, key[2], DURATIONS[0])
    check(not expected)
    return late


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx")
    parser.add_argument("--save", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    validator = verify_follow if args.follow else verify
    default = REPORT.with_name("pool-cache-follow.json") if args.follow else REPORT
    if bool(args.nginx) != bool(args.save):
        parser.error("Specify both --nginx and a new --save path")
    if args.nginx:
        data = asyncio.run(measure(args.nginx, args.follow))
        validator(data)
        with args.save.open("x") as dest:
            dest.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
    else:
        data = json.loads((args.audit or default).read_bytes())
        print(data["engine"], "late sale reads", validator(data))
        for mode in FOLLOW if args.follow else MODES:
            rows = [
                row for t in data["trials"] if t["mode"] == mode for row in t["rows"]
            ]
            print(
                mode,
                {
                    field: sum(r[field] for r in rows)
                    for field in ("public", "private", "accepted")
                },
            )


if __name__ == "__main__":
    main()
