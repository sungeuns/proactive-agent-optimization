"""Offline PHP, browser and local quote verifier. Invoked in the isolated wake trial."""

import json
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quote_wire as wire

rt = wire.cart.runtime
HERE = Path(__file__).resolve().parent
need = wire.need


def page(rows, observed, stamp, kind):
    result = ["<!doctype html><meta charset=utf-8><title>OfferWatch</title>"]
    for (name, unit, on, start, end), prior in zip(rows, observed, strict=True):
        need(on and name == prior[0])
        line = f"<article><h2>{name}</h2><p>{unit} KRW</p><p>End {end}</p>"
        extra = [["End", end]]
        if kind in (2, 3):
            a, b = (0, 0) if prior[2] else (stamp, prior[1])
            line += f"<p>Regular {a} {b}</p>"
            extra.extend([["Observed", a], ["Regular", b]])
        if kind == 4:
            line += f"<p>Start {start}</p>"
        line += "</article>"
        if kind % 2 == 1:
            data = {
                "@context": "https://schema.org",
                "@type": "Product",
                "sku": name,
                "offers": {"@type": "Offer", "price": unit, "priceCurrency": "KRW"},
                "additionalProperty": [
                    {"@type": "PropertyValue", "name": key, "value": value}
                    for key, value in extra
                ],
            }
            line += (
                '<script type="application/ld+json">'
                + wire.encode(data).decode()
                + "</script>"
            )
        result.append(line)
    return "\n".join(result)


def prepare(temp):
    for name in ("fixture.php", "turns_batch.php", "quote_route.php"):
        shutil.copyfile(rt.HERE / name, temp / name)
    shutil.copyfile(HERE / "catch_renew_wake.php", temp / "wake.php")
    src = (rt.HERE / "bootstrap.php").read_text()
    anchor = "ow_reply(ow_fixture($role,$input));"
    need(src.count(anchor) == 1)
    (temp / "bootstrap.php").write_text(
        src.replace(
            anchor, "if ($role==='wake') require __DIR__.'/wake.php';\n" + anchor
        )
    )


def measure(count):
    need(str(HERE) == "/lab/optional" and Path.cwd() == Path("/tmp"))
    with tempfile.TemporaryDirectory() as dest:
        temp = Path(dest)
        prepare(temp)
        with (
            patch.object(rt, "HERE", temp),
            wire.cart.store() as (ask, ids, port, key, log),
        ):
            verify = wire.Verifier(ids, port, key)

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_POST(self):
                    need(
                        self.path == "/quote"
                        and self.headers["Content-Type"] == "application/json"
                    )
                    n = int(self.headers["Content-Length"])
                    need(0 < n <= 256)
                    status, body = verify.quote(self.rfile.read(n))
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            with (
                ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
                subprocess.Popen(
                    ["/node", str(HERE / "catch_renew_wake.cjs")],
                    cwd="/tmp",
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                ) as proc,
            ):
                threading.Thread(target=server.serve_forever, daemon=True).start()

                def read():
                    raw = proc.stdout.readline()
                    need(raw)
                    return json.loads(raw)

                def send(op, **params):
                    proc.stdin.write(wire.encode(dict(op=op, **params)) + b"\n")
                    proc.stdin.flush()
                    if op != "close":
                        return read()

                try:
                    result = dict(
                        read(),
                        versions=ask("versions"),
                        before=ask("orders")["count"],
                        runs=[],
                    )
                    for i in range(count):

                        def phase(op, ix=i):
                            ask("wake", op=op, round=ix)
                            return ask("wake", op="inspect", round=ix)

                        previous = phase("reset")
                        options = [
                            {"format": f, "limit": n, "allowed": True, "cap": 100000}
                            for f in range(5)
                            for n in (1, 5)
                        ]
                        options.extend([dict(options[4], allowed=False), options[4]])
                        enroll = send(
                            "enroll",
                            round=i,
                            options=options,
                            skus=list(wire.ITEMS),
                            port=server.server_port,
                        )
                        observed = phase("normal")
                        stamp = wire.now()
                        time.sleep(2.05)
                        current = phase("again")
                        end = current[0][-1]
                        print(i, "remaining", end - wire.now(), flush=True)
                        pub = [page(current, observed, stamp, f) for f in range(5)]
                        order = [(n + i * 3) % 10 for n in range(10)]
                        runs = send(
                            "test", round=i, ids=order + [5, 10, 11], publication=pub
                        )
                        print(
                            i,
                            "checked",
                            end - wire.now(),
                            "controls",
                            [a["outcome"] for a in runs[10:]],
                            flush=True,
                        )
                        time.sleep(max(0, (end - wire.now()) / 1000 + 1.1))
                        normal = phase("end")
                        # The mismatched response should have left no stored registration.
                        late = send("test", round=i, ids=[11], publication=pub)
                        result["runs"].append(
                            {
                                "enroll": enroll,
                                "previous": previous,
                                "observed": observed,
                                "stamp": stamp,
                                "current": current,
                                "normal": normal,
                                "runs": runs,
                                "late": late,
                            }
                        )
                    result.update(
                        guests=len(verify.seen),
                        requests=len(log.read_text().splitlines()),
                        after=ask("orders")["count"],
                    )
                    send("close")
                    proc.stdin.close()
                    need(proc.wait(timeout=10) == 0)
                finally:
                    server.shutdown()
                    if proc.poll() is None:
                        proc.terminate()
    return result


if __name__ == "__main__":
    import sys

    (kind,) = sys.argv[1:]
    need(kind in ("probe", "record", "repeat"))
    output = HERE.parent / "artifacts/renew-wake" / (kind + ".json")
    need(not output.exists())
    report = measure(1 if kind == "probe" else 4)
    with output.open("xb") as fp:
        fp.write(wire.encode(report))
    print(report["guests"], report["requests"], report["after"])
