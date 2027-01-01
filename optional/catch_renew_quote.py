"""Meter a single HTTPS quote backed by three complete Woo Store API requests.

Default verification is offline and requires no sockets. Live trials run only in a
read-only, loopback-isolated Bubblewrap copy with temporary MariaDB and PHP.
"""

import json
import socket
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from . import catch_renew_cart as study
from . import catch_renew_cart_hint as hint
from . import catch_renew_quote_wire as wire

ROOT = study.ROOT
PLAN = study.PLAN.with_name("catch-renew-quote-plan.ko.md")
PLAN_SHA = "f5d76bb9fe1f450c19ea7bdb3d0d3f828bb8cb0ae832b3cec592f004c15a6d28"
OUT = study.OUT.with_name("catch-renew-quote.json")
OUT_ALL = OUT.with_name("catch-renew-quote-all.json")
FILES = {"primary": OUT, "all": OUT_ALL}
PINS = {
    "primary": "984ef213dad104bb3fa6508444f865b4d8b43bf017e1a45fbd51d8c776d99a46",
    "all": "d1d50518118d586bad91bbfa94a65e22280ddec3122c8ba50923c713b0263898",
}
need, exact, sha = study.need, study.exact, study.sha
COLUMNS = [
    "case",
    "step",
    "profile",
    "sku",
    "unit",
    "fee",
    "total",
    "status",
    "hello",
    "https",
    "elapsed_us",
    "store",
]
SCHEMA = {
    "columns": COLUMNS,
    "hello": ["tls_rx", "tls_tx"],
    "https": [
        "request_head",
        "request_body",
        "response_head",
        "response_body",
        "tls_rx",
        "tls_tx",
    ],
    "store": [
        "request_head",
        "request_body",
        "response_head",
        "gzip_body",
        "callbacks",
        "bootstrap_sql",
        "sql",
        "php_cpu_us",
        "sessions",
    ],
}


def sources():
    need(sha(PLAN.read_bytes()) == PLAN_SHA)
    return {
        Path(p).name: sha(Path(p).read_bytes())
        for p in (
            PLAN,
            wire.__file__,
            study.__file__,
            hint.__file__,
            study.OUT,
            hint.OUT,
        )
    }


def baseline(arm):
    need(arm in FILES)
    if arm == "primary":
        raw = hint.OUT.read_bytes()
        need(sha(raw) == hint.PIN)
        data = json.loads(raw)
        numbers = hint.validate(data)
        return data["private"], numbers["public"], numbers["after"]
    data = json.loads(study.OUT.read_bytes())
    numbers = study.read()[100]
    total = numbers["combined"]["shared"][0]
    return data, total - numbers["tls"], total


def metrics(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def run(arm):
    need(
        Path.cwd() == Path("/lab")
        and [name for _, name in socket.if_nameindex()] == ["lo"]
    )
    previous, fee, prior = baseline(arm)
    data = {
        "arm": arm,
        "sources": sources(),
        "schema": SCHEMA,
        "rows": [],
        "controls": {},
    }
    with wire.cart.store() as (ask, ids, port, key, log), wire.cart.wire.tls() as ctx:
        data["versions"] = ask("versions")
        exact(data["versions"], previous["versions"])
        data["before"] = ask("orders")["count"]
        backend = wire.Verifier(ids, port, key)
        for case in study.public.run.CASES:
            with ExitStack() as stack:
                sessions = {}
                adjusted = False
                for old in previous["rows"]:
                    name, step, profile, sku = old[:4]
                    if case != name:
                        continue
                    if case == "fare" and step == 1 and not adjusted:
                        exact(
                            ask("terms", threshold=95000, cost=4000),
                            {"fee": 4000, "minimum": 95000, "before_coupon": False},
                        )
                        adjusted = True
                    hello = [0, 0]
                    if profile not in sessions:
                        session = sessions[profile] = wire.Connection(
                            stack, ctx, backend
                        )
                        hello = [session.hello["rx"], session.hello["tx"]]
                    status, amounts, traffic, elapsed, internal = sessions[
                        profile
                    ].send(sku)
                    row = [
                        name,
                        step,
                        profile,
                        sku,
                        *(amounts or [None] * 3),
                        status,
                        hello,
                        traffic,
                        elapsed,
                        internal,
                    ]
                    data["rows"].append(row)
                    if len(data["rows"]) % 75 == 0:
                        print(arm, case, len(data["rows"]), file=sys.stderr, flush=True)
                for profile, session in sessions.items():
                    rows = [
                        row
                        for row in data["rows"]
                        if row[0] == case and row[2] == profile
                    ]
                    for idx, keyname in enumerate(("rx", "tx")):
                        exact(
                            session.stats[keyname],
                            sum(r[8][idx] + r[9][4 + idx] for r in rows),
                        )
        calls = metrics(log)
        data["guests"] = len(backend.seen)
        data["requests"] = len(calls)
        for line, record in zip(
            (c for row in data["rows"] for c in row[11]), calls, strict=True
        ):
            line.extend(record)
        # Separate guest and TLS connection for deliberate negative controls.
        wrong = wire.Verifier(ids | {"WX-101": ids["WX-102"]}, port, key)
        with ExitStack() as stack:
            control = wire.Connection(stack, ctx, wrong)
            for label in ("expired", "mismatch"):
                status, values, trace, _, internal = control.send(
                    "WX-101", expired=label == "expired"
                )
                data["controls"][label] = {
                    "status": status,
                    "held": values is None,
                    "tls": sum(trace[4:]),
                    "internal_requests": len(internal),
                }
        data["after"] = ask("orders")["count"]
        exact(len(metrics(log)), len(calls) + 3)
    data["summary"] = summarize(data, previous, fee, prior)
    return data


def positive(x):
    return type(x) is int and x > 0


def summarize(data, previous, fee, prior):
    exact(data["versions"], previous["versions"])
    exact(data["sources"], sources())
    exact(data["schema"], SCHEMA)
    exact([data["before"], data["after"]], [0, 0])
    controls = data["controls"]
    exact(sorted(controls), ["expired", "mismatch"])
    for label, status, n in (("expired", 408, 0), ("mismatch", 502, 3)):
        row = controls[label]
        need(positive(row["tls"]))
        exact(
            row,
            {"held": True, "status": status, "internal_requests": n, "tls": row["tls"]},
        )
    rows = data["rows"]
    elapsed = []
    errors = 0
    for row, old in zip(rows, previous["rows"], strict=True):
        need(len(row) == len(COLUMNS))
        exact(row[:4], old[:4])
        status, hello, trace, us, internal = row[7:]
        if old[7]:
            need(len(hello) == 2 and all(map(positive, hello)))
        else:
            exact(hello, [0, 0])
        need(len(trace) == 6 and all(map(positive, trace)))
        a, b, c, d, rx, tx = trace
        exact([rx, tx], [a + b + 22, c + d + 22])
        need(positive(us))
        elapsed.append(us)
        if status == 200 and row[4:7] == old[4:7]:
            need(all(type(v) is int for v in row[4:7]) and row[4] + row[5] == row[6])
            exact(len(internal), 3)
            nonce = "a" * 24
            exact(b, len(wire.request(row[3], nonce, 1800000000000)))
            exact(
                d,
                len(
                    wire.encode(
                        ["q1", row[3], "KRW", *row[4:7], True, 1800000000000, nonce]
                    )
                ),
            )
        else:
            errors += 1
        for ix, call in enumerate(internal):
            need(len(call) == 9 and all(type(n) is int and n >= 0 for n in call))
            head, body, header, gz, callbacks, start, queries, cpu, _ = call
            need(head and header and gz and (body == 0) == (ix == 0))
            need(callbacks == 1 and queries >= start and cpu > 0)
    elapsed.sort()
    calls = [c for r in rows for c in r[11]]
    exact(len(calls), data["requests"])
    exact(data["guests"], calls[-1][-1])
    if errors == 0:
        exact(len(rows), data["guests"])
    hello = sum(sum(r[8]) for r in rows)
    warm = sum(sum(r[9][4:]) for r in rows)
    return {
        "checks": len(rows),
        "success": len(rows) - errors,
        "errors": errors,
        "connections": sum(r[8][0] > 0 for r in rows),
        "handshake": hello,
        "tls": hello + warm,
        "public": fee,
        "total": hello + warm + fee,
        "baseline": prior,
        "internal_requests": len(calls),
        "internal_bytes": sum(sum(c[:4]) for c in calls),
        "php_cpu_us": sum(c[7] for c in calls),
        "sql": sum(c[6] for c in calls),
        "p50_us": elapsed[(len(rows) * 50 - 1) // 100],
        "p95_us": elapsed[(len(rows) * 95 - 1) // 100],
        "guests": data["guests"],
        "orders": data["after"],
    }


def verify(data, arm):
    exact(data["arm"], arm)
    expected = summarize(data, *baseline(arm))
    exact(data["summary"], expected)
    return expected


def read(arm):
    raw = FILES[arm].read_bytes()
    need(sha(raw) == PINS[arm])
    return verify(json.loads(raw), arm)


def measure(arm):
    path = FILES[arm]
    need(not path.exists())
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
        str(ROOT),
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
        "optional.catch_renew_quote",
        "--inside",
        arm,
    ]
    completed = subprocess.run(cmd, stdout=subprocess.PIPE, check=True, timeout=300)
    data = json.loads(completed.stdout)
    verified = verify(data, arm)
    raw = study.public.run.w.encode(data).encode()
    with path.open("xb") as f:
        f.write(raw)
    print(verified, sha(raw))


def main(args):
    if not args:
        for arm in FILES:
            print(arm, read(arm))
    elif len(args) == 2 and args[0] == "--measure":
        measure(args[1])
    elif len(args) == 2 and args[0] == "--inside":
        print(json.dumps(run(args[1])))
    else:
        raise ValueError("Use --measure primary or --measure all in a new copy")


if __name__ == "__main__":
    main(sys.argv[1:])
