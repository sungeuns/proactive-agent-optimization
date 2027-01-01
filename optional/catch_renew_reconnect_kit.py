"""Build a standalone price-history MCP server with a local restart experiment."""

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from .catch_renew_delivery_kit import ROOT, _zip

OUT = ROOT / "artifacts/OfferWatch-Reconnect.zip"
NAMES = (
    "pilot/renew-reconnect.ko.md",
    "examples/renew-calendar/shift.csv",
    "tools/offerwatch_renew_checkpoint.py",
    "tools/offerwatch_renew_lookup_mcp.py",
    "tools/offerwatch_renew_lookup.py",
    "tools/offerwatch_renew_calendar.py",
    "tools/offerwatch_catch_origin_mcp.py",
    "tools/offerwatch_catch_bridge.py",
)


def application():
    """Entrypoint embedded in the archive. Keep all its imports local."""
    import json
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    from tools import offerwatch_renew_checkpoint as guard
    from tools.offerwatch_renew_lookup import from_packet

    if sys.argv[1:] != ["demo"]:
        return guard.main()
    archive = str(Path(sys.argv[0]).resolve())
    requests = [
        {
            "jsonrpc": "2.0",
            "method": "initialize",
            "id": 1,
            "params": {
                "protocolVersion": guard.protocol.LEGACY,
                "clientInfo": {"name": "local-demo", "version": "1"},
                "capabilities": {},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "method": "resources/read",
            "id": 2,
            "params": {"uri": guard.public.URI},
        },
    ]
    wire = "".join(json.dumps(row) + "\n" for row in requests).encode()
    history = (
        b"sku,from_ms,to_ms,regular,unit\n"
        b"PEN,10,11,120,100\nCUP,10,11,120,100\n"
        b"PEN,20,21,120,100\nCUP,20,21,120,100\n"
    )
    accepted = history + b"PEN,30,31,120,120\nCUP,30,31,120,100\n"
    edited = accepted.replace(b"PEN,30,31,120,120", b"PEN,30,31,120,100")
    sale = b"PEN,40,41,120,100\nCUP,40,41,120,100\n"
    pack = guard.public.calendar.pack
    check = guard.check
    starts = 0

    def candidates(packet):
        return from_packet(packet, since=11, slots=2, watched=["PEN", "CUP"])["check"]

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        csv, ledger = home / "public.csv", home / "seller" / "ledger.sqlite"
        ledger.parent.mkdir(mode=0o700)

        def launch(raw, *, command="mcp", reject=False):
            nonlocal starts
            stage = home / "next.csv"
            stage.write_bytes(raw)
            stage.replace(csv)
            starts += int(command == "mcp")
            run = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    archive,
                    command,
                    "Demo",
                    str(csv),
                    str(ledger),
                ],
                cwd=home,
                input=wire if command == "mcp" else b"",
                capture_output=True,
                timeout=10,
                check=False,
            )
            if reject:
                check((run.returncode, run.stdout, run.stderr) == (2, b"", b"hold\n"))
                return run.stderr.decode().strip()
            check(run.returncode == 0 and not run.stderr)
            if command == "init":
                check(not run.stdout)
                return None
            hello, result = map(json.loads, run.stdout.splitlines())
            check(hello["id"] == 1 and "result" in hello and result["id"] == 2)
            (resource,) = result["result"]["contents"]
            packet = resource["text"].encode("ascii")
            check(resource["uri"] == guard.public.URI and packet == pack(raw))
            return candidates(packet)

        launch(history, command="init")
        before = launch(accepted)
        # A valid, same-length edit to a row accepted *after* initialization.
        check(len(edited) == len(accepted) and pack(edited) != pack(accepted))
        rewrite = launch(edited, reject=True)
        after = launch(accepted + sale)
        counterfactual = candidates(pack(edited + sale))
        check(before == counterfactual == [] and after == ["PEN"])
    report = {
        "simulation": True,
        "mcp_starts": starts,
        "before_check": before,
        "rewrite": rewrite,
        "restored_check": after,
        "if_edit_accepted": counterfactual,
        "sent": 0,
        "orders": 0,
    }
    print(json.dumps(report, sort_keys=True))
    return 0


def package():
    source = inspect.getsource(application) + "\nraise SystemExit(application())\n"
    files = {"__main__.py": source.encode(), "tools/__init__.py": b""}
    for name in NAMES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Unexpected archive input")
        files[name] = path.read_bytes()
    return _zip(files)


def verify(data):
    if data != package():
        raise ValueError("Archive differs from source")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / OUT.name
        path.write_bytes(data)
        run = subprocess.run(
            [sys.executable, "-I", "-B", "-S", str(path), "demo"],
            cwd=tmp,
            input=b"",
            capture_output=True,
            timeout=50,
            check=True,
        )
        report = json.loads(run.stdout)
        if run.stderr or report != {
            "simulation": True,
            "mcp_starts": 3,
            "before_check": [],
            "rewrite": "hold",
            "restored_check": ["PEN"],
            "if_edit_accepted": [],
            "sent": 0,
            "orders": 0,
        }:
            raise ValueError("Unexpected history after restart")
    return {
        "name": OUT.name,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "demo": report,
    }


def write(data):
    if OUT.resolve() != OUT:
        raise ValueError("Unexpected output")
    OUT.parent.mkdir(exist_ok=True)
    if OUT.exists() and OUT.read_bytes() == data:
        return
    with tempfile.TemporaryDirectory(dir=OUT.parent) as tmp:
        stage = Path(tmp) / OUT.name
        stage.write_bytes(data)
        stage.chmod(0o644)
        stage.replace(OUT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="Build and save the ZIP")
    group.add_argument("--verify", action="store_true", help="Check the saved ZIP")
    args = parser.parse_args()
    data = OUT.read_bytes() if args.verify else package()
    result = verify(data)
    if args.write:
        write(data)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
