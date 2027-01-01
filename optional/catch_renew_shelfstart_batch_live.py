"""Disconnected, disposable store runner for the many-item regional collector."""

import hashlib
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools import offerwatch_renew_shelfstart_batch as panel

from . import catch_renew_clerk_live as prior

ROOT = Path("/lab")
APP = ROOT / "artifacts/OfferWatch-CartChecks.pyz"
PHP = ROOT / "tools/offerwatch_renew_shelfstart_batch.php"
COLLECT = PHP.with_suffix(".py")
LOOP = Path(__file__).with_name("catch_renew_shelfstart_batch_loop.php")
LAB = LOOP.with_name("catch_renew_shelfstart_batch_lab.php")
SHARE = "CartLab"
ZONE = "63122"
need = panel.need


def fixture(home):
    src = home / "clerk.php"
    code = src.read_text().split("ow_reply(match($input")[0]
    begin = code.index("function ck_guest(")
    end = code.index("function ck_product()")
    guest = (
        code[begin:end]
        .replace("ck_guest($zip)", "ck_guest($zip,$sku)")
        .replace("'CL-101'", "$sku")
        .replace(
            "$p=ck_product();", "$p=wc_get_product(wc_get_product_id_by_sku($sku));"
        )
    )
    need(guest.count("$sku") == 4)
    src.write_text(
        code[:begin] + guest + code[end:] + LAB.read_text().removeprefix("<?php")
    )


def stage(ask, r, bad=""):
    prices = [
        [95000, 100000, 96000],
        [96000, 96000, 96000],
        [95000, 95000, 95000],
        [100000, 96000, 96000],
        [95000, 98000, 97000],
    ]
    return ask(
        "clerk",
        op="change",
        prices=[(95000, 100000, 96000)[r - 1]] + [x[r - 1] for x in prices] * 3,
        fee=4000 + int(r == 2),
        held=int(r == 2),
        bad=bad,
    )


def load(call, allow, n, rev, method):
    before = panel.now()
    start = time.perf_counter_ns()
    keys = panel.approval(allow.read_bytes())
    need(len(keys) == n)
    procs = []

    def visit(script, *args):
        p = call("eval-file", script, *args)
        if p.returncode or not p.stdout:
            raise RuntimeError(
                f"Collector {method} refused at {rev} {n}, status {p.returncode}, hold={b'hold' in p.stderr}"
            )
        procs.append(len(p.stdout))
        return p.stdout

    if method == "serial":
        rows = [panel.HEADER]
        for key in keys:
            data = json.loads(visit(prior.PHP, *key))
            need(data[:3] == list(key))
            rows.append(",".join(map(str, [*key, rev, *data[3:]])))
        csv = ("\n".join(rows) + "\n").encode()
    else:
        csv = visit(PHP if method == "shared" else LOOP, allow, str(rev))
    samples = []
    for i, row in enumerate(panel.lines(csv)):
        shop, sku, zone, r, *values = row.split(",")
        need(keys[i] == (shop, sku, zone) and int(r) == rev)
        samples.append([int(x) for x in values])
    need(len(samples) == n)
    elapsed = time.perf_counter_ns() - start
    return {
        "kind": method,
        "start": before,
        "end": panel.now(),
        "ns": elapsed,
        "sizes": procs,
        "samples": samples,
    }, csv


def run_python(script, *args, raw=b""):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-S", script, *args],
        input=raw,
        check=False,
        capture_output=True,
        timeout=8,
    )


def device(home, r, allow, packet):
    public = home / "public"
    csv = public / "current.csv"
    at = panel.now()
    proc = run_python(COLLECT, "start" if r == 1 else "next", allow, public, raw=packet)
    need(proc.returncode == 0 and int(proc.stdout) == csv.stat().st_size)
    out = {
        "before": at,
        "published": panel.now(),
        "bytes": int(proc.stdout),
        "results": {},
    }
    only = home / "latest.csv"
    only.write_bytes(packet)
    for channel in ("history", "direct", "latest"):
        db = home / (channel + ".db")
        if r == 1:
            cmd = ["enroll", db, csv, home / "limits.csv", "--consent"]
        elif r == 2 and channel != "direct":
            continue
        else:
            cmd = ["inspect", db, csv if channel == "history" else only]
        p = run_python(APP, *cmd)
        need(p.returncode == 0)
        out["results"][channel] = [json.loads(p.stdout), panel.now()]
    return out


def approval(ids):
    data = "".join(f"{SHARE},{sku},{ZONE},{pk}\n" for sku, pk in ids)
    return (panel.APPROVAL + "\n" + data).encode()


def failures(home, ask, call, ids, allow):
    issues = []
    for test in ["id", "sku", "duplicate", "zone", "hide_last", "formula"]:
        bad = home / "bad.csv"
        raw = approval(ids)
        if test == "id":
            raw = approval([*ids[:-1], [ids[-1][0], ids[0][1] + 999999]])
        elif test == "sku":
            raw = raw.replace(b"SKU-015", b"SKU-MISSING")
        elif test == "duplicate":
            raw = approval([*ids[:-1], ids[0]])
        elif test == "zone":
            raw = raw.replace(b"63122", b"99999")
        else:
            stage(ask, 3, test)
        bad.write_bytes(raw)
        failed = call("eval-file", PHP, bad, "4")
        issues.append(
            [
                test,
                failed.returncode,
                len(failed.stdout),
                b"Batch: hold" in failed.stderr,
            ]
        )
    directory = home / "public"
    broken = run_python(COLLECT, "next", allow, directory)
    inspect = run_python(APP, "inspect", home / "history.db", directory / "current.csv")
    return {
        "issues": issues,
        "empty": [broken.returncode, inspect.returncode, len(inspect.stdout)],
    }


def trial(home, smoke):
    with prior.store(home) as (ask, call):
        fixture(home)
        cli = call("--version")
        need(cli.returncode == 0)
        ids = ask("clerk", op="setup")
        need(len(ids) == 16)
        allow = home / "approved.csv"
        allow.write_bytes(approval(ids))
        single = home / "one.csv"
        single.write_bytes(approval(ids[:1]))
        limits = home / "limits.csv"
        limits.write_text(
            "sku,budget_krw\n" + "".join(f"{sku},100000\n" for sku, _ in ids)
        )
        limits.chmod(0o600)
        data = {
            "ids": ids,
            "versions": ask("versions"),
            "app": hashlib.sha256(APP.read_bytes()).hexdigest(),
            "cli": cli.stdout.decode().strip(),
            "frames": [],
        }
        methods = ["serial", "loop", "shared"]
        for r in range(1, 2 if smoke else 4):
            frame = {"edit": stage(ask, r), "one": [], "batch": [], "carts": []}
            order = methods[r - 1 :] + methods[: r - 1]
            for method in order:
                one, _ = load(call, single, 1, r, method)
                frame["one"].append(one)
            for method in ["shared"] if smoke else order:
                row, packet = load(call, allow, 16, r, method)
                frame["batch"].append(row)
                print(
                    "stage",
                    r,
                    method,
                    round(row["ns"] / 1e6),
                    "ms",
                    file=sys.stderr,
                    flush=True,
                )
                if method == "shared":
                    frame["device"] = device(home, r, allow, packet)
            for sku, _ in ids:
                oracle = ask("clerk", op="guest", sku=sku)
                frame["carts"].append(oracle)
                if smoke:
                    break
            data["frames"].append(frame)
        if not smoke:
            data["denied"] = failures(home, ask, call, ids, allow)
        data["end"] = ask("clerk", op="close")
        return data


if __name__ == "__main__":
    need(
        Path.cwd() == ROOT
        and [n for _, n in socket.if_nameindex()] == ["lo"]
        and sys.argv[1:] in (["--run"], ["--smoke"])
    )
    with tempfile.TemporaryDirectory() as tmp:
        print(
            json.dumps(
                trial(Path(tmp), sys.argv[1] == "--smoke"),
                sort_keys=True,
                separators=(",", ":"),
            )
        )
