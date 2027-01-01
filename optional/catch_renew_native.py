"""Paired local q1 server-side measurements. Offline verification by default."""

import json
import subprocess
import sys
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from . import catch_renew_native_wire as lab
from . import catch_renew_quote as quote

need, exact, sha, wire = quote.need, quote.exact, quote.sha, quote.wire
PLAN = quote.PLAN.with_name("catch-renew-native-plan.ko.md")
PLAN_SHA = "ce7f239a20b563e55d94c3828761773d9e6855a87f7ce9f43af8a7467e8ec2cf"
OUT = quote.OUT.with_name("catch-renew-native.json")
PIN = "7536ff299df6bc6fcdf1cebffe8ef6c4aa6e06bcc18948bed2883c9d5e0f0bd8"
ARMS = ("baseline", "native")
STORE = [
    *quote.SCHEMA["store"][:3],
    "response_body",
    *quote.SCHEMA["store"][4:],
    "session_bytes",
    "handler_writes",
    "controller_statuses",
    "session_mutations",
]
SCHEMA = quote.SCHEMA | {"store": STORE, "session_mutations": ["upserts", "deletes"]}


@lru_cache(maxsize=1)
def previous():
    quote.read("primary")
    return json.loads(quote.OUT.read_bytes())


def sources():
    exact(sha(PLAN.read_bytes()), PLAN_SHA)
    rt = wire.cart.runtime
    return {
        Path(f).name: sha(Path(f).read_bytes())
        for f in (
            PLAN,
            quote.OUT,
            quote.__file__,
            wire.__file__,
            wire.cart.__file__,
            lab.__file__,
            lab.PHP,
            wire.cart.quote_http.__file__,
            rt.__file__,
            rt.HERE / "turns_batch.php",
            rt.HERE / "fixture.php",
            rt.HERE / "bootstrap.php",
        )
    }


def sample(arm):
    need(arm in ARMS)
    native = arm == "native"
    old = previous()
    rows = []
    data = {"rows": rows, "controls": {}}
    with lab.store(native) as (ask, ids, port, key, log), lab.cart.wire.tls() as ctx:
        data["versions"] = ask("versions")
        exact(data["versions"], old["versions"])
        data["before"] = ask("orders")["count"]
        backend = (lab.Verifier if native else wire.Verifier)(ids, port, key)
        for case in quote.study.public.run.CASES:
            with ExitStack() as stack:
                sessions = {}
                adjusted = False
                for prior in old["rows"]:
                    name, step, profile, sku = prior[:4]
                    if name != case:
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
                    rows.append(
                        [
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
                    )
                for profile, session in sessions.items():
                    group = [r for r in rows if r[0] == case and r[2] == profile]
                    for i, name in enumerate(("rx", "tx")):
                        exact(
                            session.stats[name],
                            sum(r[8][i] + r[9][4 + i] for r in group),
                        )
                print(arm, case, len(rows), file=sys.stderr, flush=True)
        calls = quote.metrics(log)
        for receipt, metrics in zip(
            (c for r in rows for c in r[11]), calls, strict=True
        ):
            receipt.extend(metrics)
        tokens = (log.parent / "guests").read_text().splitlines()
        data["guests"] = len(set(tokens))
        exact(len(tokens), len(rows))
        if not native:
            exact(data["guests"], len(backend.seen))
        # Both negative controls use a separate TLS connection outside the accounting window.
        with ExitStack() as stack:
            control = wire.Connection(stack, ctx, backend)
            for label in ("expired", "sold_out"):
                if label == "sold_out":
                    pid = ids["WX-101"]
                    exact(ask("update", id=pid, stock=False), {"id": pid})
                start = len(quote.metrics(log))
                status, amounts, trace, _, internal = control.send(
                    "WX-101", expired=label == "expired"
                )
                extra = quote.metrics(log)[start:]
                exact(len(extra), len(internal))
                data["controls"][label] = {
                    "status": status,
                    "held": amounts is None,
                    "tls": sum(trace[4:]),
                    "internal_requests": len(internal),
                    "controller_statuses": [s for call in extra for s in call[7]],
                    "sessions": (extra or calls)[-1][4],
                }
        data["after"] = ask("orders")["count"]
    data["summary"] = summarize(data, arm)
    print(arm, data["summary"], data["controls"], file=sys.stderr, flush=True)
    return data


def summarize(data, arm):
    need(arm in ARMS)
    native = arm == "native"
    old = previous()
    exact(data["versions"], old["versions"])
    exact([data["before"], data["after"]], [0, 0])
    rows = data["rows"]
    errors = 0
    for row, prior in zip(rows, old["rows"], strict=True):
        exact(len(row), len(quote.COLUMNS))
        exact(row[:4], prior[:4])
        status, hello, traffic, elapsed, receipts = row[7:]
        exact(hello, prior[8])
        need(quote.positive(elapsed))
        need(len(traffic) == 6 and all(map(quote.positive, traffic)))
        a, b, c, d, rx, tx = traffic
        exact([rx, tx], [a + b + 22, c + d + 22])
        good = status == 200 and row[4:7] == prior[4:7]
        if good:
            exact(row[4:7], prior[4:7])
            exact(traffic, prior[9])
            exact(len(receipts), 1 if native else 3)
        else:
            errors += 1
        for i, call in enumerate(receipts):
            exact(len(call), len(STORE))
            (
                head,
                body,
                rhead,
                payload,
                count,
                start,
                queries,
                cpu,
                sessions,
                size,
                writes,
                codes,
                mutations,
            ) = call
            need(all(type(n) is int and n >= 0 for n in call[:11] + mutations))
            need(head and rhead and payload and cpu and start and start <= queries)
            need(len(mutations) == 2 and sum(mutations) <= writes <= queries - start)
            need((sessions == 0) == (size == 0) and count == len(codes))
            if good:
                exact(codes, [200, 200, 201] if native else [[200], [200], [201]][i])
                if native:
                    exact([body, payload], [b, d])
                else:
                    need((body == 0) == (i == 0))
    exact(data["guests"], len(rows))
    controls = data["controls"]
    exact(sorted(controls), ["expired", "sold_out"])
    all_calls = [c for r in rows for c in r[11]]
    for label, status, codes, n in (
        ("expired", 408, [], 0),
        ("sold_out", 502, [200, 200, 400], 1 if native else 3),
    ):
        control = controls[label]
        need(quote.positive(control["tls"]))
        need(type(control["sessions"]) is int and control["sessions"] >= 0)
        if not n:
            exact(control["sessions"], all_calls[-1][8])
        exact(
            control,
            {
                "status": status,
                "held": True,
                "tls": control["tls"],
                "internal_requests": n,
                "controller_statuses": codes,
                "sessions": control["sessions"],
            },
        )
    public = old["summary"]["public"]
    hello = sum(sum(row[8]) for row in rows)
    tls = hello + sum(sum(row[9][4:]) for row in rows)
    times = sorted(r[10] for r in rows)
    return {
        "checks": len(rows),
        "success": len(rows) - errors,
        "errors": errors,
        "connections": sum(r[8][0] > 0 for r in rows),
        "handshake": hello,
        "tls": tls,
        "public": public,
        "total": tls + public,
        "baseline": old["summary"]["total"],
        "internal_requests": len(all_calls),
        "internal_bytes": sum(sum(c[:4]) for c in all_calls),
        "callbacks": sum(c[4] for c in all_calls),
        "php_cpu_us": sum(c[7] for c in all_calls),
        "sql": sum(c[6] for c in all_calls),
        "bootstrap_sql": sum(c[5] for c in all_calls),
        "handler_sql": sum(c[6] - c[5] for c in all_calls),
        "handler_writes": sum(c[10] for c in all_calls),
        "session_upserts": sum(c[12][0] for c in all_calls),
        "session_deletes": sum(c[12][1] for c in all_calls),
        "p50_us": times[(len(rows) * 50 - 1) // 100],
        "p95_us": times[(len(rows) * 95 - 1) // 100],
        "guests": data["guests"],
        "orders": data["after"],
        "sessions": all_calls[-1][8],
        "session_bytes": all_calls[-1][9],
        "peak_sessions": max(c[8] for c in all_calls),
        "peak_session_bytes": max(c[9] for c in all_calls),
    }


def verify(data):
    exact(data["schema"], SCHEMA)
    exact(data["sources"], sources())
    stats = {}
    for arm in ARMS:
        stats[arm] = summarize(data[arm], arm)
        exact(data[arm]["summary"], stats[arm])
    return stats


def read():
    raw = OUT.read_bytes()
    exact(sha(raw), PIN)
    return verify(json.loads(raw))


def measure():
    need(not OUT.exists())
    args = [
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
        str(quote.ROOT),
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
        "optional.catch_renew_native",
        "--inside",
    ]
    result = subprocess.run(args, stdout=subprocess.PIPE, check=True, timeout=300)
    data = json.loads(result.stdout)
    verify(data)
    raw = quote.study.public.run.w.encode(data).encode()
    with OUT.open("xb") as f:
        f.write(raw)
    print(sha(raw))


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        print(
            json.dumps(
                {"schema": SCHEMA, "sources": sources(), **{a: sample(a) for a in ARMS}}
            )
        )
    elif sys.argv[1:] == ["--measure"]:
        measure()
    elif not sys.argv[1:]:
        print(read())
    else:
        raise ValueError("Use --measure only in a new copy without a recorded run")
