"""Isolated event collector experiment. Import store() only inside the disposable lab."""

import json
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "tools/offerwatch_renew_capture.php"
ZONES = ["63122", "04524"]
STEPS = [
    [95000, 4000, 4000, 0],
    [96000, 4000, 4000, 0],
    [96000, 4001, 4000, 0],
    [96000, 4000, 4000, 0],
    [96000, 4000, 4000, 1],
    [96000, 9000, 4001, 1],
    [96000, 4000, 4000, 1],
    [96000, 4000, 4000, 0],
    [99000, 1000, 1000, 0],
    [99000, 1001, 1000, 0],
    [99000, 1000, 1000, 0],
    [96000, 4000, 4000, 0],
    [120000, 4000, 4000, 0],
    [95000, 4000, 4000, 0],
    [95000, 0, 3000, 0],
    [95000, 4000, 4000, 0],
]


def need(x):
    if not x:
        raise ValueError("Unexpected capture lab state")


@contextmanager
def store(*, capture=True):
    need(Path.cwd() == Path("/lab") and [n for _, n in socket.if_nameindex()] == ["lo"])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        bootstrap = (runtime.HERE / "bootstrap.php").read_text()
        entry = "if ($role==='discovery') {"
        need(bootstrap.count(entry) == 1)
        (folder / "bootstrap.php").write_text(
            bootstrap.replace(
                entry,
                "if ($role==='clerk') require __DIR__.'/clerk.php';\n"
                "if ($role==='capture') require __DIR__.'/capture.php';\n" + entry,
            )
        )
        clerk = (HERE / "catch_renew_clerk.php").read_text()
        dispatch = "ow_reply(match($input['op']){"
        need(clerk.count(dispatch) == 1)
        (folder / "clerk.php").write_text(
            clerk.replace(dispatch, "if ($role==='clerk') " + dispatch)
        )
        (folder / "capture.php").write_text(
            (HERE / "catch_renew_capture.php").read_text()
        )
        (folder / "patch.php").write_text((runtime.HERE / "patch.php").read_text())
        unpack = runtime.unpack
        lab = None

        def mount(dest):
            nonlocal lab
            lab = dest
            unpack(dest)

        with (
            patch.object(runtime, "HERE", folder),
            patch.object(runtime, "unpack", mount),
            runtime.store(bytecode=True) as run,
        ):

            def ask(role, **kw):
                need(role in ("versions", "clerk", "capture"))
                result = run(role, **kw)
                if capture and role == "clerk" and kw.get("op") == "setup":
                    (lab / "capture").mkdir(mode=0o700)
                    plugins = lab / "wordpress/wp-content/mu-plugins"
                    plugins.mkdir(exist_ok=True)
                    with (plugins / PLUGIN.name).open("xb") as dest:
                        dest.write(PLUGIN.read_bytes())
                return result

            ask.lab = lab
            yield ask


def smoke():
    with store() as ask:
        print(ask("clerk", op="setup"))
        for state in STEPS[:8]:
            print(ask("clerk", op="change", state=state))
            d = ask("capture", op="read")
            print(d["status"], d["records"][-1] if "records" in d else None)
            need(d["status"] == "ok")
        print(d["csv"])
        print(ask("clerk", op="close"))


def millis():
    return time.time_ns() // 1000000


def blocked_edit(ask, capture, steps):
    """A genuine independent cart can see a deliberately split edit."""
    with ThreadPoolExecutor(max_workers=1) as workers:
        job = workers.submit(ask, "capture", op="batch", states=steps, barrier=True)
        try:
            limit = time.monotonic() + 6
            while not (ask.lab / "mid").exists():
                if job.done():
                    job.result()
                need(time.monotonic() < limit)
                time.sleep(0.004)
            state = ask("capture", op="read") if capture else ask("versions")
            guest = ask("clerk", op="guest", zip=ZONES[0])
        finally:
            (ask.lab / "resume").touch()
        return job.result() | {
            "interim": guest,
            "interim_export": state if capture else None,
        }


def operation(ask, capture, n, steps):
    t = millis()
    start = time.perf_counter_ns()
    if n == 9:
        d = blocked_edit(ask, capture, steps)
    elif len(steps) == 1:
        d = {"steps": [ask("clerk", op="change", state=steps[0])]}
    else:
        d = ask("capture", op="batch", states=steps)
    d.update(wall_us=(time.perf_counter_ns() - start) // 1000, begin=t, finish=millis())
    return d


def trial(capture):
    with store(capture=capture) as ask:
        data = {
            "versions": ask("versions"),
            "seed": ask("clerk", op="setup"),
            "frames": [],
        }
        prev = {}
        records = []
        for rev, step in enumerate(STEPS, 1):
            states = {
                9: [[99000, 4000, 4000, 0], step],
                12: [[96000, 1000, 1000, 0], step],
            }.get(rev, [step])
            event = operation(ask, capture, rev, states)
            if capture:
                start = time.perf_counter_ns()
                doc = ask("capture", op="read")
                event["export_us"] = (time.perf_counter_ns() - start) // 1000
                need(doc.get("status") == "ok")
                need(doc["records"][:-1] == records)
                records = doc["records"]
                event["bytes"] = [len(doc["csv"][z].encode()) for z in ZONES]
                need(all(doc["csv"][z].startswith(prev.get(z, "")) for z in ZONES))
                prev = doc["csv"]
            else:
                ask("versions")
            event["guests"] = [ask("clerk", op="guest", zip=z) for z in ZONES]
            data["frames"].append(event)
            print("capture" if capture else "base", rev, flush=True, file=sys.stderr)
        states = [[95000, 4001 - i % 2, 4000, 0] for i in range(24)]
        data["burst"] = operation(ask, capture, 17, states)
        if capture:
            data.update(records=records, csv=prev)
            after = ask("capture", op="read")
            need(after["records"][:-1] == records)
            data["burst"]["record"] = after["records"][-1]
            data["misses"] = []
            for fee in [5001, 4000]:
                put = ask("capture", op="miss", state=[95000, fee, 4000, 0])
                old = ask("capture", op="read")
                need(old == after)
                data["misses"].append(
                    {
                        "edit": put,
                        "plate": len(old["records"]),
                        "last": old["records"][-1],
                        "guest": ask("clerk", op="guest", zip=ZONES[0]),
                    }
                )
            data["refresh"] = ask("capture", op="refresh")
            new = ask("capture", op="read")
            need(new["records"][:-1] == after["records"])
            data["refresh"]["record"] = new["records"][-1]
            data["abort"] = ask("capture", op="abort", state=[95000, 5001, 4000, 0])
            data["blocked"] = ask("capture", op="read")
        data["end"] = ask("clerk", op="close")
        return data


def unsupported():
    with store() as ask:
        seed = ask("clerk", op="setup")
        ask("clerk", op="change", state=STEPS[0])
        prev = ask("capture", op="read")
        err = ask("clerk", op="change", state=STEPS[0], unsupported="formula")
        out = ask("capture", op="read")
        fixed = ask("clerk", op="change", state=STEPS[0])
        return {
            "seed": seed,
            "before": prev["status"],
            "formula": err,
            "after": out,
            "fixed": fixed,
            "again": ask("capture", op="read"),
            "end": ask("clerk", op="close"),
        }


def run():
    start = millis()
    d = trial(True)
    d["baseline"] = trial(False)
    d["invalid"] = unsupported()
    d.update(start=start, finish=millis())
    return d


if __name__ == "__main__":
    need(sys.argv[1:] in (["--smoke"], ["--run"]))
    if sys.argv[1] == "--smoke":
        smoke()
    else:
        print(json.dumps(run(), separators=(",", ":"), allow_nan=False))
