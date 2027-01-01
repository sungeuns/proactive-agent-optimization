"""Native Woo Cart-Token and _fields baselines, using the frozen private TLS meter."""

import gzip
import http.client
import json
import re
import socket
import subprocess
import sys
import time
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quote as quote

study = quote.study
cart = study.cart
need, exact, sha = study.need, study.exact, study.sha
PLAN = study.PLAN.with_name("catch-renew-fields-plan.ko.md")
PLAN_SHA = "a9cbadcf162412cbd098b2899af8a766c2b77d88e9c8893e5ca5680cd97608d2"
MODES = ("combined", "token", "fields", "mixed")
PINS = {
    "combined": "a9e2dd049432d62d67c98c2773d4ad04e01e457052c6b3ee3c0f533dfc19d95d",
    "token": "7de0102e5671cc774e513d49efe42b57afcb50f637189a0fefa060ca931b0f42",
    "fields": "6d0e7ce375e7b2d75c0df5aa10a6cbf7e6809dc62caa5d9de6b4e2130a4477c8",
    "mixed": "cc87b76b972ec1edd562906595017efccce484833fd20819a03e68b36210e372",
}
START = ("items", "coupons", "errors")
ADD = (*START, "shipping_address")
MASKS = (
    START,
    ADD,
    (
        *ADD,
        "items_count",
        "needs_shipping",
        "has_calculated_shipping",
        "shipping_rates",
        "totals",
    ),
)


def output(mode):
    need(mode in MODES)
    suffix = {
        "combined": "",
        "token": "-token",
        "fields": "-projection",
        "mixed": "-mixed",
    }[mode]
    return study.OUT.with_name(f"catch-renew-fields{suffix}.json")


def project(index, mode):
    return mode != "token" and (mode != "mixed" or index < 2)


def target(index, mode):
    need(mode in MODES and type(index) is int and 0 <= index < 3)
    return cart.ROUTES[index] + (
        "?_fields=" + ",".join(MASKS[index]) if project(index, mode) else ""
    )


def auth(headers, index, mode):
    if not index:
        need(not headers)
        return {}
    need(headers.get("Cart-Token"))
    if mode == "fields":
        need(headers.get("Nonce"))
        return headers.copy()
    return {"Cart-Token": headers["Cart-Token"]}


def assurances(doc, index, mode):
    if project(index, mode):
        exact(sorted(doc), sorted(MASKS[index]))
    need(doc["errors"] == [] and doc["coupons"] == [])
    if index == 2:
        (item,) = doc["items"]
        need(
            item["backorders_allowed"] is False
            and item["show_backorder_badge"] is False
        )
        need(item["prices"]["price"] == item["totals"]["line_total"])
        limits = item["quantity_limits"]
        need(limits["minimum"] <= 1 <= limits["maximum"])
        need(doc["needs_shipping"] is True and doc["has_calculated_shipping"] is True)
        for field in ("total_price", "total_shipping", "total_items"):
            need(re.fullmatch("0|[1-9][0-9]{0,10}", doc["totals"][field]))
        need(doc["totals"]["total_items"] == item["totals"]["line_total"])


class Native(cart.Session):
    mode = "combined"

    def call(self, route, headers, data=None):
        i = cart.ROUTES.index(route)
        need((data is None) == (i == 0))
        method = "GET" if i == 0 else "POST"
        payload = b"" if not i else quote.wire.encode(data)
        fields = {
            "Host": self.host,
            "X-OW-Lab": self.key,
            "Accept-Encoding": "gzip",
            **auth(headers, i, self.mode),
        }
        if i:
            fields.update(
                {
                    "Content-Type": "application/json",
                    "Content-Length": str(len(payload)),
                }
            )
        need(all("\r" not in s and "\n" not in s for s in fields.values()))
        path = target(i, self.mode)
        head = (
            f"{method} /wp-json/wc/store/v1/{path} HTTP/1.1\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
            + "\r\n"
        ).encode("ascii")
        raw = head + payload
        before = self.stats.copy()
        self.client.sendall(raw)
        received = self.reader.read(len(raw))
        need(received == raw)
        answer = cart.forward(received, self.port)
        need(len(answer) < 65536)
        self.tls.write(answer)
        got = bytearray()
        while len(got) < len(answer):
            block = self.client.recv(len(answer) - len(got))
            need(block)
            got.extend(block)
        need(got == answer)
        with http.client.HTTPResponse(cart.quote_http.Memory(bytes(got))) as reply:
            reply.begin()
            if reply.status != (201 if i == 2 else 200):
                raise RuntimeError(f"Stage {i} HTTP {reply.status}")
            need(reply.getheader("Content-Encoding") == "gzip")
            body = reply.read()
            doc = json.loads(gzip.decompress(body))
            assurances(doc, i, self.mode)
            headers.clear()
            for name in ("Nonce", "Cart-Token"):
                if reply.getheader(name):
                    headers[name] = reply.getheader(name)
            need(headers.get("Cart-Token"))
            return doc, [
                reply.status,
                len(head),
                len(payload),
                len(answer) - len(body),
                len(body),
                self.stats["rx"] - before["rx"],
                self.stats["tx"] - before["tx"],
            ]

    def check(self, *args):
        start = time.monotonic_ns()
        result = super().check(*args)
        need(time.monotonic_ns() - start < 10_000_000_000)
        return result


@lru_cache(maxsize=1)
def old():
    raw = quote.hint.OUT.read_bytes()
    need(sha(raw) == quote.hint.PIN)
    data = json.loads(raw)
    tasks = quote.hint.scenarios(False)[0]
    prior = study.validate(data["private"], tasks)[100]
    return tasks, data["private"]["rows"], prior


def sources(mode):
    need(sha(PLAN.read_bytes()) == PLAN_SHA)
    extra = {}
    if mode == "mixed":
        digest = sha(PLAN.with_name("catch-renew-fields-mixed-plan.ko.md").read_bytes())
        need(
            digest == "6fb45e4e621c4378a4bfe6401765d9c1e3f18d2559b32a1e39022c4ce07f11db"
        )
        extra["supplement"] = digest
    return {
        **extra,
        "plan": PLAN_SHA,
        "prior": quote.hint.PIN,
        "quote": quote.PINS["primary"],
        "meter": sha(Path(cart.__file__).read_bytes()),
    }


def run(mode):
    need(
        Path.cwd() == Path("/lab")
        and [name for _, name in socket.if_nameindex()] == ["lo"]
    )
    meta = sources(mode)
    tasks, _, _ = old()
    with patch.object(Native, "mode", mode), patch.object(cart, "Session", Native):
        trial = study.measure(tasks[0])
    return {"mode": mode, "sources": meta, "private": trial}


def check(data, mode):
    exact(sorted(data), ["mode", "private", "sources"])
    exact(data["mode"], mode)
    exact(data["sources"], sources(mode))
    tasks, prior, old_summary = old()
    trial = data["private"]
    numbers = study.validate(trial, tasks)[100]
    exact(numbers["connections"], 30)
    exact(numbers["handshake"], old_summary["handshake"])
    rows = trial["rows"]
    for row, oldrow in zip(rows, prior, strict=True):
        exact(row[:7], oldrow[:7])
        exact(bool(row[7]), bool(oldrow[7]))
        for i, (call, original) in enumerate(zip(row[9], oldrow[9], strict=True)):
            # Same request contents except query projection and outgoing Nonce line.
            delta = (
                len(target(i, mode))
                - len(cart.ROUTES[i])
                - (19 if i and mode != "fields" else 0)
            )
            exact(call[1], original[1] + delta)
            exact(call[2], original[2])
    groups = [
        [sum(row[9][i][j] for row in rows) for j in range(1, 7)] for i in range(3)
    ]
    return {
        "checks": len(rows),
        "connections": numbers["connections"],
        "tls": numbers["tls"],
        "handshake": numbers["handshake"],
        "total": numbers["tls"] + 18535,
        "prior": old_summary["tls"] + 18535,
        "stages": groups,
    }


def measure(mode):
    dest = output(mode)
    need(not dest.exists())
    cmd = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/sbin",
        "/sbin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--ro-bind",
        "/etc",
        "/etc",
        "--ro-bind",
        sys.base_prefix,
        "/python",
        "--ro-bind",
        str(study.ROOT),
        "/lab",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/python/bin:/usr/bin:/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--chdir",
        "/lab",
        "/python/bin/python3",
        "-B",
        "-S",
        "-m",
        "optional.catch_renew_fields",
        "--inside",
        mode,
    ]
    raw = subprocess.run(cmd, stdout=subprocess.PIPE, check=True, timeout=210).stdout
    data = json.loads(raw)
    with dest.open("xb") as f:
        f.write(raw)
    print(mode, sha(raw), check(data, mode), flush=True)


def read(mode):
    raw = output(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    return check(json.loads(raw), mode)


def main(args):
    if not args:
        print("quote", quote.read("primary"))
        for mode in MODES:
            print(mode, read(mode))
    elif len(args) == 2 and args[0] == "--inside":
        from contextlib import redirect_stdout

        with redirect_stdout(sys.stderr):
            result = run(args[1])
        print(study.public.run.w.encode(result))
    elif len(args) == 2 and args[0] == "--measure":
        measure(args[1])
    else:
        raise ValueError(
            "Pass --measure combined, token, fields or mixed, or no arguments"
        )


if __name__ == "__main__":
    main(sys.argv[1:])
