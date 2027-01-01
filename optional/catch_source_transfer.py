"""Loopback HTTP/1.1 byte accounting with real CSV publication and mirror recovery."""

import argparse
import gzip
import inspect
import json
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from tools import offerwatch_catch_source as seller
from tools import offerwatch_catch_source_cli as cli
from tools.sale_times import unique

from . import catch_follow_range as wire
from .catch_kit import wake_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, Client, digest, need

PLAN = ROOT / "research/catch-source-transfer-plan.ko.md"
FILE = ROOT / "results/measured/catch-source-transfer.json"
PLAN_SHA = "26e448a4db244ba30bbfe67c677d862afd8510fdad6304a90192c8a2eb6ea6bd"
WAKE_SHA = "dd23edf0239e6314288a6295d4e347dac7b51a07de6f86cf490284438cba05fd"
PIN = "65ac40cd83650b4a9272f96e53fb39d8a325de7f9cd8329b9b59fa9daace7c8a"
SERIES = "Store"
PROFILES = ("sparse", "dense")
ARMS = ("latest", "full", "range", "suffix")
FAULTS = ("truncated", "omitted", "wrong_digest", "rewrite", "rollback")
VISITS = (tuple(range(1, 6)), tuple(range(9, 17)))
SEQUENCE = sum(VISITS, ())
N = 2000
START = 1735689600


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA and digest(wake_app()) == WAKE_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "wake": WAKE_SHA,
        "seller": digest(Path(seller.__file__).read_bytes()),
        "csv": digest(Path(seller.feed.__file__).read_bytes()),
        "mirror": digest(inspect.getsource(cli.mirror).encode()),
        "loopback": digest(Path(wire.__file__).read_bytes()),
        "client": digest(inspect.getsource(Client).encode()),
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
    }


def units(i, t):
    return int(digest(f"price-{i}-{t}".encode())[:8], 16)


def fixtures(profile, shop=None):
    # The verifier reconstructs the expected pages directly. The measurement
    # must independently obtain those same bytes from the real CSV publisher.
    prices = [units(i, 0) % 60000 for i in range(N)]
    journal = b""
    previous = []
    data = {}
    shas = []
    for n in range(1, 17):
        if n > 1:
            changes = range(N) if profile == "dense" else [(137 * n) % N]
            for i in changes:
                prices[i] = (prices[i] + 1 + units(i, n) % 59999) % 60000
        at = START + n
        stamp = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        totals = {f"ITEM{i:04}": p + 59000 for i, p in enumerate(prices)}
        lines = ["id,mpn,price,shipping,availability,observed_at\n"]
        lines.extend(
            f"{key},WC-{key},{total - 4000} KRW,KR:::4000 KRW,in_stock,{stamp}\n"
            for key, total in totals.items()
        )
        raw = "".join(lines).encode("ascii")
        shas.append(digest(raw))
        page = seller.pages.publish(SERIES, previous + [[at, totals]])
        previous = [[at, totals]]
        edits = json.loads(page)[4]
        need(
            len(edits) == 1
            and len(edits[0][1]) == (N if n == 1 or profile == "dense" else 1)
        )
        journal += page + b"\n"
        if shop:
            receipt = seller.publish(SERIES, shop, raw)
            exact(
                receipt,
                {
                    "status": "posted",
                    "end": at,
                    "bytes": len(journal),
                    "sha256": digest(journal),
                    "units": N,
                },
            )
            need(shop.read_bytes() == journal)
        data[n] = (seller.wake.encode([at, totals]), journal)
    return data, {
        "source_csv": shas,
        "last_journal": digest(journal),
        "journal_bytes": len(journal),
    }


class Handler(wire.Handler):
    """A gzip response over a new resource starting at a complete line boundary."""

    def do_GET(self):
        path, raw, start, encoding, mode = self.server.fixture
        if mode != "suffix":
            super().do_GET()
            return
        need(self.path == path and self.request_version == "HTTP/1.1")
        need(
            self.headers.get("Host") == wire.HOST and self.headers.get("Range") is None
        )
        need(self.headers["Accept-Encoding"] == encoding == "gzip")
        need(0 < start < len(raw) and raw[start - 1] == 10)
        payload = gzip.compress(raw[start:], compresslevel=6, mtime=0)
        head = (
            "\r\n".join(
                [
                    "HTTP/1.1 200 OK",
                    "Date: " + self.date_time_string(),
                    "Content-Type: application/octet-stream",
                    "Accept-Ranges: none",
                    "Vary: Accept-Encoding",
                    "X-Full-SHA256: " + digest(raw),
                    "Content-Encoding: gzip",
                    f"Content-Length: {len(payload)}",
                ]
            )
            + "\r\n\r\n"
        ).encode("ascii")
        self.server.headers_sent += len(head)
        self.wfile.write(head)
        self.wfile.write(payload)


def request(server, client, arm, n, raw, prior):
    path = f"/store/{n}.json"
    encoding = "identity" if arm == "range" else "gzip"
    start = len(prior) if arm in ("range", "suffix") else 0
    sha = digest(raw)
    if arm == "suffix" and start:
        path += f"?after={start}"
        server.fixture = (path, raw, start, encoding, "suffix")
        client.request(
            "GET", path, headers={"Host": wire.HOST, "Accept-Encoding": "gzip"}
        )
        with client.getresponse() as response:
            need(
                response.version == 11
                and response.status == 200
                and not response.will_close
            )
            need(response.getheader("Content-Range") is None)
            need(
                response.getheader("X-Full-SHA256") == sha
                and response.getheader("Content-Encoding") == "gzip"
            )
            payload = response.read()
            need(response.getheader("Content-Length") == str(len(payload)))
            return gzip.decompress(payload), len(payload)
    server.fixture = (path, raw, start, encoding, None)
    copy, size = wire.fetch(
        client, path, prior if start else b"", (len(raw), sha), encoding
    )
    return copy[start:], size


def costs(rows):
    req, headers, body = (
        sum(column) for column in zip(*(r[1:] for r in rows), strict=True)
    )
    return {
        "request_bytes": req,
        "response_headers": headers,
        "body_bytes": body,
        "total_bytes": req + headers + body,
    }


def summary(rows, connections, verified, unchanged):
    return {
        "receipts": rows,
        "connections": connections,
        "verified": verified,
        "unchanged": unchanged,
        "startup": costs(rows[:1]),
        "resume": costs([row for row in rows if row[0] == 9]),
        "other": costs([row for row in rows if row[0] not in (1, 9)]),
        **costs(rows),
    }


def transfer(server, data, arm, target):
    initial = server.connections
    rows = []
    verified = unchanged = 0
    for visits in VISITS:
        with closing(Client(*server.server_address, timeout=20)) as client:
            for n in visits:
                # After a disconnect only the persisted local file supplies the offset.
                prior = target.read_bytes() if target.is_file() else b""
                raw = data[n][int(arm != "latest")]
                before = client.sent
                headers = server.headers_sent
                packet, count = request(server, client, arm, n, raw, prior)
                rows.append(
                    [n, client.sent - before, server.headers_sent - headers, count]
                )
                if arm == "latest":
                    need(packet == raw)
                    at, prices = json.loads(packet)
                    need(at == START + n and len(prices) == N)
                else:
                    sha = digest(raw)
                    result = cli.mirror(SERIES, target, sha, packet)
                    need(
                        result["status"] == "synced"
                        and result["lines"] == n
                        and target.read_bytes() == raw
                    )
                    inode = target.stat().st_ino
                    replay = cli.mirror(SERIES, target, sha, packet)
                    need(
                        replay == result | {"status": "unchanged"}
                        and target.stat().st_ino == inode
                    )
                    unchanged += 1
                verified += 1
    return summary(rows, server.connections - initial, verified, unchanged)


def failures(folder, data):
    before, after = (data[i][1] for i in [5, 9])
    tail = after[len(before) :]
    # Change only a historical price, preserving a valid SKU and the new rows.
    old = str(json.loads(data[1][0])[1]["ITEM0000"]).encode()
    altered = after.replace(old, str(int(old) + 1).encode(), 1)
    need(altered != after and altered.endswith(tail))
    tests = {
        "truncated": (tail[:-1], digest(after)),
        "omitted": (tail.split(b"\n", 1)[1], digest(after)),
        "wrong_digest": (tail, digest(data[10][1])),
        "rewrite": (altered, digest(altered)),
        "rollback": (data[4][1], digest(data[4][1])),
    }
    passed = []
    for name, (incoming, token) in tests.items():
        path = folder / name
        cli.mirror(SERIES, path, digest(before), before)
        try:
            cli.mirror(SERIES, path, token, incoming)
        except ValueError:
            need(path.read_bytes() == before)
        else:
            raise AssertionError("bad public revision accepted")
        need(cli.mirror(SERIES, path, digest(after), tail)["status"] == "synced")
        need(path.read_bytes() == after)
        passed.append(name)
    return passed


def measure():
    result = {"sources": sources(), "samples": {}}
    with tempfile.TemporaryDirectory() as tmp, wire.loopback() as server:
        server.RequestHandlerClass = Handler
        for profile in PROFILES:
            root = Path(tmp).resolve() / profile
            root.mkdir()
            data, meta = fixtures(profile, root / "shop")
            result["samples"][profile] = meta | {
                "arms": {arm: transfer(server, data, arm, root / arm) for arm in ARMS},
                "held_then_recovered": failures(root, data),
            }
    return check(result)


def check(doc):
    exact(doc["sources"], sources())
    exact(sorted(doc["samples"]), sorted(PROFILES))
    for profile, item in doc["samples"].items():
        data, meta = fixtures(profile)
        exact(item, meta | {"arms": item["arms"], "held_then_recovered": list(FAULTS)})
        exact(sorted(item["arms"]), sorted(ARMS))
        for arm, run in item["arms"].items():
            rows = run["receipts"]
            exact([r[0] for r in rows], list(SEQUENCE))
            need(
                all(
                    len(r) == 4 and all(type(n) is int and n > 0 for n in r)
                    for r in rows
                )
            )
            exact(
                run,
                summary(
                    rows, 2, len(SEQUENCE), 0 if arm == "latest" else len(SEQUENCE)
                ),
            )
            if arm == "range":
                prior = 0
                for n, _, _, size in rows:
                    length = len(data[n][1])
                    need(size == length - prior)
                    prior = length
                need(run["body_bytes"] == meta["journal_bytes"])
        exact(item["arms"]["full"]["startup"], item["arms"]["suffix"]["startup"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli_options = argparse.ArgumentParser(description=__doc__)
    modes = cli_options.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = cli_options.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as out:
            out.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(doc, measure())
    for profile, sample in doc["samples"].items():
        for arm, entry in sample["arms"].items():
            print(
                profile,
                arm,
                entry["total_bytes"],
                entry["startup"]["total_bytes"],
                entry["resume"]["total_bytes"],
            )
