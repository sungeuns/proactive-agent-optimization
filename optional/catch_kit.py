"""Build a runnable, dependency-free archive and exercise the Korean walkthrough."""

import argparse
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import ROOT, digest, need

KIT = ROOT / "artifacts/OfferWatch-Catch.zip"
GUIDE = ROOT / "pilot/catch.ko.md"
PARTS = [
    "tools/offerwatch_catch" + ext + ".py"
    for ext in (
        "",
        "_fit",
        "_local",
        "_second",
        "_budget",
        "_inbox",
        "_preview",
        "_wire",
        "_carry",
        "_spacing",
        "_pages",
        "_follow",
    )
] + [
    "tools/lantern_latch_pulse_gap_window_overlap_run.py",
    "optional/lantern_latch_pulse_gap_window_overlap_shop_gate.py",
]


def ring_app():
    # Keep this one-use watcher separate from the earlier Follow entry point.
    sources = [
        "tools/offerwatch_catch_" + name + ".py"
        for name in ("ring_gate", "ring", "follow", "pages", "carry", "wire", "inbox")
    ] + ["tools/lantern_latch_pulse_gap_window_overlap_run.py"]
    files = {name: (ROOT / name).read_bytes() for name in sources}
    files["tools/__init__.py"] = b""
    files["__main__.py"] = b"from tools.offerwatch_catch_ring_gate import run\nrun()\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), body)
    return buf.getvalue()


def finish_app():
    """An isolated stdlib zipapp for the publisher, MCP and the private device."""
    sources = [
        "tools/offerwatch_catch_" + name + ".py"
        for name in (
            "finish",
            "finish_mcp",
            "ring",
            "follow",
            "pages",
            "carry",
            "wire",
            "inbox",
        )
    ] + PARTS[-2:]
    files = {name: (ROOT / name).read_bytes() for name in sources}
    files["tools/__init__.py"] = files["optional/__init__.py"] = b""
    files["__main__.py"] = b"from tools.offerwatch_catch_finish import run\nrun()\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), body)
    return buf.getvalue()


def wake_app():
    """Bundle the same private watch and a separate opt-in subscription client."""
    with zipfile.ZipFile(io.BytesIO(finish_app())) as prior:
        files = {key: prior.read(key) for key in prior.namelist()}
    for part in ("wake", "wake_client", "wake_mcp"):
        file = "tools/offerwatch_catch_" + part + ".py"
        files[file] = (ROOT / file).read_bytes()
    files["__main__.py"] = b"from tools.offerwatch_catch_wake import run\nrun()\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for key, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(key), body)
    return buf.getvalue()


def scout_app():
    """Keep the tested Wake archive intact and add an optional local mirror guard."""
    with zipfile.ZipFile(io.BytesIO(wake_app())) as prior:
        files = {key: prior.read(key) for key in prior.namelist()}
    file = "tools/offerwatch_catch_scout.py"
    files[file] = (ROOT / file).read_bytes()
    files["__main__.py"] = b"from tools.offerwatch_catch_scout import run\nrun()\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for key, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(key), body)
    return buf.getvalue()


def source_app():
    """Add the dated seller importer and private checkout to the tested Scout app."""
    with zipfile.ZipFile(io.BytesIO(scout_app())) as prior:
        files = {key: prior.read(key) for key in prior.namelist()}
    for module in (
        "lantern_latch_pulse_csv",
        "offerwatch_catch_source",
        "offerwatch_catch_source_cart",
        "offerwatch_catch_source_cli",
    ):
        file = "tools/" + module + ".py"
        files[file] = (ROOT / file).read_bytes()
    files["__main__.py"] = b"from tools.offerwatch_catch_source_cli import run\nrun()\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for key, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(key), body)
    return buf.getvalue()


def sync_app():
    """Keep the standalone Source release reproducible for earlier studies."""
    with zipfile.ZipFile(io.BytesIO(source_app())) as prior:
        files = {key: prior.read(key) for key in prior.namelist()}
    for suffix in ("", "_client", "_lab"):
        name = "tools/offerwatch_catch_sync" + suffix + ".py"
        files[name] = (ROOT / name).read_bytes()
    files["__main__.py"] = (
        b"from tools.offerwatch_catch_sync_client import run\nrun()\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for key, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(key), body)
    return buf.getvalue()


def signal_app():
    """Replay only on temporary, isolated loopback origins."""
    with zipfile.ZipFile(io.BytesIO(sync_app())) as prior:
        files = {name: prior.read(name) for name in prior.namelist()}
    for module in (
        "tools/offerwatch_catch_signal.py",
        "optional/catch_signal_client.py",
        "optional/catch_signal_lab.py",
        "optional/catch_signal_stage.py",
    ):
        files[module] = (ROOT / module).read_bytes()
    files["__main__.py"] = b"from tools.offerwatch_catch_signal import run\nrun()\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), body)
    return buf.getvalue()


def signal_examples():
    from tools.offerwatch_catch_source import pages
    from tools.offerwatch_catch_source_cli import sample

    files = {}
    previous = []
    journal = b""
    for i, fee in enumerate((4000, 7000, 4000)):
        at = 1767225600 + i * 60
        files[f"samples/{i + 1:02d}.csv"] = sample(at, fee)
        last = [[at, {"BOOK": 95000 + fee, "PEN": 2000}]]
        journal += pages.publish("Store", previous + last) + b"\n"
        previous = last
    files["Store.jsonl"] = journal
    return files


def signal_files():
    return {
        **signal_examples(),
        "OfferWatch-Signal.pyz": signal_app(),
        "START-SIGNAL.ko.md": (ROOT / "pilot/catch-signal.ko.md").read_bytes(),
        "START-SIGNAL-NODE.ko.md": (
            ROOT / "pilot/catch-signal-node.ko.md"
        ).read_bytes(),
        "START-SIGNAL-BRIDGE.ko.md": (
            ROOT / "pilot/catch-signal-bridge.ko.md"
        ).read_bytes(),
        **{
            name: (ROOT / "optional" / name).read_bytes()
            for name in (
                "catch_signal_lab.py",
                "catch_signal_node.py",
                "catch_signal_node.cjs",
                "catch_signal_bridge.py",
            )
        },
    }


def signal_starter():
    """A runnable, standalone starter. The containing results page is excluded."""
    files = signal_files()
    files.update(
        {
            "START.ko.md": (ROOT / "pilot/catch-signal-start.ko.md").read_bytes(),
            "OfferWatch-Sync.pyz": sync_app(),
            "OfferWatch-Source.pyz": source_app(),
            "OfferWatch-Scout.pyz": scout_app(),
            "catch-scout.ko.html": (ROOT / "docs/catch-scout.ko.html").read_bytes(),
        }
    )
    for guide in (
        "signal",
        "signal-node",
        "signal-bridge",
        "sync",
        "source",
        "source-cart",
        "scout",
    ):
        files[f"START-{guide.upper()}.ko.md"] = (
            ROOT / f"pilot/catch-{guide}.ko.md"
        ).read_bytes()
        files["START.ko.md"] = files["START.ko.md"].replace(
            f"](catch-{guide}.ko.md)".encode(),
            f"](START-{guide.upper()}.ko.md)".encode(),
        )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), body, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def build():
    files = {
        "__main__.py": b"from tools.offerwatch_catch_local import run\nrun()\n",
        "tools/__init__.py": b"",
        "optional/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
        # Catch is itself an executable archive. Keep the demo's Python
        # modules out of the import path used by existing Follow devices.
        "OfferWatch-Signal.zip": signal_starter(),
        "catch-signal.ko.html": (ROOT / "docs/catch-signal.ko.html").read_bytes(),
        "START-SYNC.ko.md": (ROOT / "pilot/catch-sync.ko.md").read_bytes(),
        "OfferWatch-Sync.pyz": sync_app(),
        "START-SOURCE.ko.md": (ROOT / "pilot/catch-source.ko.md").read_bytes(),
        "START-SOURCE-CART.ko.md": (
            ROOT / "pilot/catch-source-cart.ko.md"
        ).read_bytes(),
        "OfferWatch-Source.pyz": source_app(),
        "START-SCOUT.ko.md": (ROOT / "pilot/catch-scout.ko.md").read_bytes(),
        "START-SCOUT-HOST.ko.md": (ROOT / "pilot/catch-scout-host.ko.md").read_bytes(),
        "catch-scout.ko.html": (ROOT / "docs/catch-scout.ko.html").read_bytes(),
        "OfferWatch-Scout.pyz": scout_app(),
        "START-WAKE.ko.md": (ROOT / "pilot/catch-wake.ko.md").read_bytes(),
        "START-WAKE-MCP.ko.md": (ROOT / "pilot/catch-wake-mcp.ko.md").read_bytes(),
        "catch-wake.ko.html": (ROOT / "docs/catch-wake.ko.html").read_bytes(),
        "OfferWatch-Wake.pyz": wake_app(),
        "START-FINISH.ko.md": (ROOT / "pilot/catch-finish.ko.md").read_bytes(),
        "START-FINISH-MCP.ko.md": (ROOT / "pilot/catch-finish-mcp.ko.md").read_bytes(),
        "catch-finish.ko.html": (ROOT / "docs/catch-finish.ko.html").read_bytes(),
        "OfferWatch-Finish.pyz": finish_app(),
        "START-WIRE.ko.md": (ROOT / "pilot/catch-wire.ko.md").read_bytes(),
        "START-CARRY.ko.md": (ROOT / "pilot/catch-carry.ko.md").read_bytes(),
        "START-PAGES.ko.md": (ROOT / "pilot/catch-pages.ko.md").read_bytes(),
        "START-FOLLOW.ko.md": (ROOT / "pilot/catch-follow.ko.md").read_bytes(),
        "START-RING.ko.md": (ROOT / "pilot/catch-ring.ko.md").read_bytes(),
        "catch-ring.ko.html": (ROOT / "docs/catch-ring.ko.html").read_bytes(),
        "catch-ring.js": (ROOT / "docs/catch-ring.js").read_bytes(),
        "OfferWatch-Ring.pyz": ring_app(),
        "catch-follow.ko.html": (ROOT / "docs/catch-follow.ko.html").read_bytes(),
        "catch-follow.js": (ROOT / "docs/catch-follow.js").read_bytes(),
        "catch-pages.ko.html": (ROOT / "docs/catch-pages.ko.html").read_bytes(),
        "catch-pages.js": (ROOT / "docs/catch-pages.js").read_bytes(),
        "catch-carry.ko.html": (ROOT / "docs/catch-carry.ko.html").read_bytes(),
        "catch-carry.js": (ROOT / "docs/catch-carry.js").read_bytes(),
        "catch-once.js": (ROOT / "docs/catch-once.js").read_bytes(),
        "catch-wire.md": (ROOT / "pilot/catch-wire.md").read_bytes(),
        "catch-vectors.json": (ROOT / "pilot/catch-vectors.json").read_bytes(),
        "catch-reader.go": (ROOT / "tools/catch-reader.go").read_bytes(),
        "catch-reader.js": (ROOT / "docs/catch-reader.js").read_bytes(),
        "catch-absence.js": (ROOT / "docs/catch-absence.js").read_bytes(),
        "catch-seller.js": (ROOT / "docs/catch-seller.js").read_bytes(),
        "catch-wire.ko.html": (ROOT / "docs/catch-wire.ko.html").read_bytes(),
        "catch.ko.html": (ROOT / "docs/catch.ko.html").read_bytes(),
        "catch-store.ko.html": (ROOT / "docs/catch-store.ko.html").read_bytes(),
        "catch-card.ko.html": (ROOT / "docs/catch-card.ko.html").read_bytes(),
        "catch-surface.js": (ROOT / "docs/catch-surface.js").read_bytes(),
        "catch-mount.js": (ROOT / "docs/catch-mount.js").read_bytes(),
    }
    for path in PARTS:
        files[path] = (ROOT / path).read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), body)
    return buf.getvalue()


def test(data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / KIT.name
        path.write_bytes(data)
        with zipfile.ZipFile(path) as z:
            need(z.testzip() is None and len(z.namelist()) == 64)
            need(z.read("OfferWatch-Signal.zip") == signal_starter())
            need(
                {name for name in z.namelist() if name.endswith(".py")}
                == {*PARTS, "__main__.py", "tools/__init__.py", "optional/__init__.py"}
            )
            need(
                z.read("catch-signal.ko.html")
                == (ROOT / "docs/catch-signal.ko.html").read_bytes()
            )
            need(z.read("OfferWatch-Sync.pyz") == sync_app())
            need(
                z.read("START-SYNC.ko.md")
                == (ROOT / "pilot/catch-sync.ko.md").read_bytes()
            )
            need(z.read("OfferWatch-Source.pyz") == source_app())
            for suffix in ("", "-cart"):
                need(
                    z.read("START-SOURCE" + suffix.upper() + ".ko.md")
                    == (ROOT / ("pilot/catch-source" + suffix + ".ko.md")).read_bytes()
                )
            need(z.read("OfferWatch-Scout.pyz") == scout_app())
            for suffix in ("", "-host"):
                need(
                    z.read("START-SCOUT" + suffix.upper() + ".ko.md")
                    == (ROOT / ("pilot/catch-scout" + suffix + ".ko.md")).read_bytes()
                )
            need(z.read("OfferWatch-Wake.pyz") == wake_app())
            for suffix in ("", "-mcp"):
                need(
                    z.read("START-WAKE" + suffix.upper() + ".ko.md")
                    == (ROOT / ("pilot/catch-wake" + suffix + ".ko.md")).read_bytes()
                )
            need(z.read("OfferWatch-Finish.pyz") == finish_app())
            for suffix in ("", "-mcp"):
                need(
                    z.read("START-FINISH" + suffix.upper() + ".ko.md")
                    == (ROOT / ("pilot/catch-finish" + suffix + ".ko.md")).read_bytes()
                )
            z.extract("OfferWatch-Finish.pyz", tmp)
            need(z.read("OfferWatch-Ring.pyz") == ring_app())
            need(
                z.read("START-RING.ko.md")
                == (ROOT / "pilot/catch-ring.ko.md").read_bytes()
            )
            z.extract("OfferWatch-Ring.pyz", tmp)
            for asset in (
                "catch-scout.ko.html",
                "catch-wake.ko.html",
                "catch-finish.ko.html",
                "catch-ring.ko.html",
                "catch-ring.js",
                "catch-follow.ko.html",
                "catch-follow.js",
                "catch-pages.ko.html",
                "catch-pages.js",
                "catch-once.js",
                "catch-carry.ko.html",
                "catch-carry.js",
                "catch-wire.ko.html",
                "catch-reader.js",
                "catch-absence.js",
                "catch-seller.js",
                "catch-card.ko.html",
                "catch-store.ko.html",
                "catch-surface.js",
                "catch-mount.js",
            ):
                need(z.read(asset) == (ROOT / "docs" / asset).read_bytes())
            exact(z.read("START.ko.md").decode(), GUIDE.read_text())
            exact(
                z.read("START-FOLLOW.ko.md").decode(),
                (ROOT / "pilot/catch-follow.ko.md").read_text(),
            )
        cmd = [sys.executable, "-I", "-B", "-S", path.name]
        demo = json.loads(
            subprocess.check_output(
                [*cmd[:-1], "OfferWatch-Finish.pyz", "demo"], cwd=tmp, timeout=10
            )
        )
        exact(demo["steps"], ["waiting", "ready", "fetch", "checkout"])
        exact(demo["card"]["total"], 99000)
        exact(demo["repeat"], "spent")

        def invoke(*args, source=b"", blocked=False):
            item = subprocess.run(
                [*cmd, *args],
                cwd=tmp,
                input=source,
                capture_output=True,
                timeout=10,
                check=False,
            )
            if blocked:
                need(
                    item.returncode == 2
                    and item.stderr == b"hold\n"
                    and not item.stdout
                )
            else:
                need(item.returncode == 0 and not item.stderr)
            return item.stdout

        demo = json.loads(invoke("demo"))
        exact(
            json.loads(
                invoke(
                    "spacing",
                    "two",
                    source=b'{"at":100,"from":120,"to":99,"stop":10800}',
                )
            ),
            {"check_at": [160, 1300, 8500], "sent": False, "scheduled": False},
        )
        cfg = Path(tmp) / "one.json"
        cfg.write_bytes(b'{"sku":"BOOK","series":"Store","cap":100000,"stop":14000}')
        cfg.chmod(0o600)
        sheets = invoke(
            "pages",
            "export",
            "Store",
            "100",
            source=b"hour,sku,total\n0,BOOK,99000\n1,BOOK,120000\n2,BOOK,99000\n3,BOOK,98000\n",
        ).splitlines()
        need(len(sheets) == 4)
        ring_args = [sys.executable, "-I", "-B", "-S", "OfferWatch-Ring.pyz"]

        def ring_result(op, *args, source=b""):
            item = subprocess.run(
                [*ring_args, op, "ring.db", *args],
                input=source,
                cwd=tmp,
                capture_output=True,
                timeout=10,
                check=True,
            )
            need(not item.stderr)
            return json.loads(item.stdout)

        exact(
            ring_result("init", cfg.name, "100", "100", source=sheets[0])["status"],
            "waiting",
        )
        exact(ring_result("offer", "100", "100")["tools"], [])
        exact(
            ring_result("hint", "3700", "3700", source=sheets[1])["status"], "waiting"
        )
        exact(ring_result("hint", "7300", "7300", source=sheets[2])["status"], "ready")
        exact(
            [
                tool["function"]["name"]
                for tool in ring_result("offer", "7300", "7300")["tools"]
            ],
            ["verify_watch", "stay_idle"],
        )
        exact(
            ring_result(
                "decide",
                "7300",
                "7300",
                "7300",
                source=b'{"name":"verify_watch","arguments":{}}',
            )["status"],
            "fetch",
        )
        exact(
            ring_result("check", "10900", "10900", source=b"\n".join(sheets) + b"\n")[
                "total"
            ],
            98000,
        )
        exact(ring_result("claim", "10900", "10900")["status"], "spent")
        follow_db = "demo-follow.db"
        full = b"\n".join(sheets) + b"\n"
        exact(
            json.loads(
                invoke(
                    "follow",
                    "init",
                    follow_db,
                    cfg.name,
                    "100",
                    "100",
                    source=sheets[0] + b"\n",
                )
            )["status"],
            "stored",
        )
        invoke(
            "follow",
            "sync",
            follow_db,
            "10900",
            "10900",
            source=full[:-1],
            blocked=True,
        )
        exact(
            json.loads(
                invoke("follow", "sync", follow_db, "10900", "10900", source=full)
            )["status"],
            "stored",
        )
        summary = json.loads(invoke("follow", "status", follow_db, "10900", "10900"))
        exact(
            summary,
            {
                "status": "review",
                "sent": False,
                "scheduled": False,
                "may_display": False,
            },
        )
        exact(
            json.loads(invoke("follow", "take", follow_db, "10900", "10900"))["total"],
            98000,
        )
        exact(
            json.loads(invoke("follow", "take", follow_db, "10900", "10900"))["status"],
            "empty",
        )
        path_arg = "demo-pages.db"

        def submit(op, *args, source=b"", blocked=False):
            body = invoke("pages", op, path_arg, *args, source=source, blocked=blocked)
            return None if blocked else json.loads(body)

        exact(
            submit("init", cfg.name, "100", "100", source=sheets[0])["status"], "stored"
        )
        submit("sync", "10900", "10900", source=sheets[-1], blocked=True)
        for j, raw in enumerate(sheets[1:], 1):
            exact(
                submit("sync", str(100 + 3600 * j), "10900", source=raw)["status"],
                "stored",
            )
        exact(submit("sync", "10900", "10900", source=sheets[-1])["status"], "replay")
        ticket = submit("take", "10900", "10901")
        exact(
            [ticket["status"], ticket["total"], ticket["over_at"]],
            ["review", 98000, 3700],
        )
        exact(submit("take", "10900", "10901")["status"], "empty")
        exact(submit("withdraw")["status"], "withdrawn")
        for op, at, tables in (
            ("init", "1", b'[[1,{"BOOK":120000}]]'),
            ("sync", "2", b'[[1,{"BOOK":120000}],[2,{"BOOK":99000}]]'),
            ("sync", "3", b'[[2,{"BOOK":99000}],[3,{"BOOK":98000}]]'),
        ):
            raw = invoke("inbox", "publish", "run", "Store", source=tables)
            args = [cfg.name] if op == "init" else []
            exact(
                json.loads(invoke("carry", op, "one.db", *args, at, at, source=raw))[
                    "status"
                ],
                "stored",
            )
        result = json.loads(invoke("carry", "take", "one.db", "3", "3"))
        need(
            result["status"] == "review"
            and result["over_at"] == 1
            and result["total"] == 98000
        )
        exact(
            json.loads(invoke("carry", "take", "one.db", "3", "3"))["status"], "empty"
        )
        for role, count in (("seller", 10), ("agent", 29)):
            cases = invoke("wire", "cases", role)
            replies = invoke("wire", role, source=cases)
            exact(
                json.loads(invoke("wire", "verify", role, source=replies)),
                {"role": role, "passed": count},
            )
            invoke("wire", "verify", role, source=replies + b"{}\n", blocked=True)
        exact(
            json.loads(invoke("inbox", "demo")),
            {
                "status": "compared",
                "reviews": {"html": "empty", "json": "empty", "run": "review"},
                "sent": False,
                "may_display": False,
                "duplicates": 0,
            },
        )
        invoke("inbox", blocked=True)
        for mode in ("html", "json", "run"):
            cfg = Path(tmp) / "settings.json"
            cfg.write_text(
                json.dumps(
                    {
                        "mode": mode,
                        "series": "Store",
                        "sku": "BOOK",
                        "cap": 100000,
                        "stop": 7,
                        "wait": True,
                    }
                )
            )
            cfg.chmod(0o600)
            start = b'[[1,{"BOOK":99000}]]'
            end = b'[[1,{"BOOK":99000}],[2,{"BOOK":120000}],[3,{"BOOK":99000}]]'
            key = mode + ".db"
            first = invoke("inbox", "publish", mode, "Store", source=start)
            last = invoke("inbox", "publish", mode, "Store", source=end)
            if mode == "run":
                table = invoke("inbox", "publish", "table", "Store", source=end)
                need(invoke("inbox", "normalize", "Store", "3", source=table) == last)
                invoke("inbox", "normalize", "Store", "2", source=table, blocked=True)
                data = json.loads(
                    invoke("inbox", "compare", "Store", "BOOK", "100000", source=end)
                )
                reports = data["forms"]
                exact(
                    [
                        reports[k]["review"]["status"]
                        for k in ("html", "json", "table", "run")
                    ],
                    ["empty", "empty", "review", "review"],
                )
                exact(reports["table"]["bytes"], len(table))
                exact(reports["run"]["bytes"], len(last))
                invoke(
                    "inbox",
                    "compare",
                    "Store",
                    "BOOK",
                    "100000",
                    source=start,
                    blocked=True,
                )

            def status(op, *args, source=b"", key=key):
                reply = json.loads(invoke("inbox", op, key, *args, source=source))
                need(
                    not reply["sent"]
                    and not reply["scheduled"]
                    and not reply["may_display"]
                )
                return reply["status"]

            need(status("init", cfg.name, "1", "1", source=first) == "stored")
            need(status("sync", "3", "3", source=last) == "stored")
            need(status("sync", "3", "3", source=last) == "replay")
            for _ in range(2):
                need(
                    status("peek", "3", "3") == ("review" if mode == "run" else "empty")
                )
            need(status("take", "3", "3") == ("review" if mode == "run" else "empty"))
            need(status("take", "3", "3") == "empty")
            need(status("withdraw") == "withdrawn")
            need(status("take", "3", "4") == "withdrawn")
        trace = GUIDE.read_bytes().split(b"<<'TIMES'\n", 1)[1].split(b"\nTIMES\n", 1)[0]
        timing = json.loads(invoke("timers", "1000", source=trace))
        need(timing["sent"] is False and timing["common_misses"] == 1)
        need(timing["policies"]["parallel_1"]["test_misses"] == 2)
        need(timing["policies"]["limit_15"]["within_budget"] is False)
        need("상한 초과" in invoke("timing", "1000", source=trace).decode())
        invoke("timers", "0", source=trace, blocked=True)
        exact(
            demo,
            {
                "entry": 2,
                "total": 99000,
                "sku": "BOOK",
                "tick": 3,
                "status": "review",
                "may_display": False,
                "sent": False,
                "duplicates": 0,
                "withdrawn": True,
            },
        )
        csv = GUIDE.read_bytes().split(b"<<'CSV'\n", 1)[1].split(b"\nCSV\n", 1)[0]
        report = invoke("explain", "100000", "2", "3", source=csv).decode()
        need(
            "두 번 더 4시" in report
            and "BOOK" in report
            and "확인가 99,000원" in report
        )
        for hours, want in (
            ([], [1, 1, 1, 1]),
            (["2"], [0, 1, 1, 1]),
            (["2", "3"], [0, 0, 0, 1]),
            (["2", "3", "4"], [0, 0, 0, 0]),
        ):
            score = json.loads(invoke("fit", "100000", *hours, source=csv))
            exact(
                [score[k]["valid"] for k in ("instant", "bundle", "repeat", "twice")],
                want,
            )
            need(score["eligible"] == 1 and score["reachable"] == want[-1])
        need(
            not invoke(
                "shop", "store.db", "1", "Store", "twice", source=b'{"BOOK":120000}'
            )
        )
        first = invoke("update", "store.db", "2", source=b'{"BOOK":98000}')
        second = invoke("update", "store.db", "3", source=b'{"BOOK":99000}')
        third = invoke("update", "store.db", "4", source=b'{"BOOK":100000}')
        need(first and second and third)
        invoke("update", "store.db", "4", source=b'{"BOOK":99000}', blocked=True)
        key = "book.db"

        def device(op, *args, source=b""):
            return json.loads(invoke(op, key, *args, source=source))["status"]

        user = b'{"series":"Store","sku":"BOOK","cap":100000,"until":6}'
        need(device("watch", "1", source=user) == "started")
        invoke("sync", key, "4", source=first, blocked=True)
        need(device("sync", "4", source=third) == "queued")
        need(device("sync", "4", source=third) == "replay")
        need(device("take", "4") == "review")
        need(device("take", "4") == "empty")
        need(device("withdraw") == "withdrawn")
        need(device("take", "4") == "withdrawn")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build", action="store_true")
    args = cli.parse_args()
    buf = build()
    test(buf)
    if args.build:
        KIT.parent.mkdir(exist_ok=True)
        if KIT.exists():
            need(KIT.resolve() == KIT and KIT.read_bytes() == buf)
        else:
            with KIT.open("xb") as output:
                output.write(buf)
    print(len(buf), digest(buf))


if __name__ == "__main__":
    main()
