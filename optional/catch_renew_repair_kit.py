"""Bundle a standalone merchant and private-agent trial. No network or user credentials."""

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from .catch_renew_delivery_kit import ROOT, _zip

OUT = ROOT / "artifacts/OfferWatch-Repair.zip"
FILES = (
    "docs/renew-repair.ko.html",
    "pilot/renew-repair.ko.md",
    "tools/offerwatch_renew_calendar.py",
    "tools/offerwatch_renew_repair.py",
)


def application():
    import json
    import sys
    from pathlib import Path

    from tools import offerwatch_renew_repair as p

    def example():
        rows = []
        schedule = []
        prices = {"BAG": 60000, "BOX": 20000, "CUP": 16000, "PEN": 10000}
        start = 1767225600000
        for i, names in enumerate([[], ["CUP"], ["BAG", "PEN"], ["PEN"], []]):
            at = start + i * 3600000
            entries = [
                [n, v, v if n in names else 3 * v // 4, n not in names]
                for n, v in prices.items()
            ]
            blob = p.frame(at, at + 100, entries)
            rows.append(p.decode(blob))
            schedule.append([at, at + 100, p.digest(blob)])
        manifest = [start, list(prices), schedule]
        full = p.encode([manifest, rows])
        rows[1][2].pop(2)
        rows[2][2][-1][-1] = True
        return p.encode([manifest, rows]), full

    def parse(raw):
        p.check(len(raw) <= p.LIMIT)
        req = json.loads(raw.decode("ascii"))
        p.check(type(req) is list and len(req) == 2)
        m, frames = req
        p.check(type(frames) is list)
        out = []
        for row in frames:
            p.check(row is None or type(row) is list and len(row) == 3)
            out.append(None if row is None else p.frame(*row))
        return m, out

    def restore(damaged, original):
        manifest, frames = parse(damaged)
        trusted, backups = parse(original)
        p.check(p.encode(manifest) == p.encode(trusted))
        _, audit = p.resolve(trusted, backups, None)
        p.check(all(status == "ok" for _, status, _ in audit))
        p.check(all(tag[2] is not None for tag in trusted[2]))
        return p.resolve(trusted, frames, backups.__getitem__)

    args = sys.argv[1:]
    if not args or args[0] not in ("demo", "example", "original", "recover"):
        return p.main(args)
    try:
        if args[0] == "recover":
            p.check(len(args) == 2)
            with Path(args[1]).open("rb") as f:
                saved = f.read(p.LIMIT + 1)
            output, _ = restore(sys.stdin.buffer.read(p.LIMIT + 1), saved)
        else:
            p.check(len(args) == 1)
            damaged, original = example()
            if args == ["demo"]:
                initial, _ = p.resolve(*parse(damaged), None)
                good, log = restore(damaged, original)

                def decide(body, strict):
                    return p.read(
                        body, since=1767227400000, review=1767240000000, strict=strict
                    )[0]

                output = p.encode(
                    {
                        "strict": decide(initial, True),
                        "witness": decide(initial, False),
                        "restored": decide(good, True),
                        "recovered_slots": [i for i, s, _ in log if s == "restored"],
                        "sent": 0,
                        "orders": 0,
                    }
                )
            else:
                output = original if args == ["original"] else damaged
        sys.stdout.buffer.write(output)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        print("hold", file=sys.stderr)
        return 2
    return 0


def package():
    content = {
        "__main__.py": (
            inspect.getsource(application) + "\nraise SystemExit(application())\n"
        ).encode(),
        "tools/__init__.py": b"",
    }
    for name in FILES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Unexpected kit input")
        content[name] = path.read_bytes()
    return _zip(content)


def check(data):
    if data != package():
        raise ValueError("Archive is out of date")
    with tempfile.TemporaryDirectory() as tmp:
        destination = Path(tmp) / OUT.name
        destination.write_bytes(data)
        process = subprocess.run(
            [sys.executable, "-B", "-I", "-S", str(destination), "demo"],
            cwd=tmp,
            capture_output=True,
            timeout=10,
            check=True,
        )
        report = json.loads(process.stdout)
        if process.stderr or report != {
            "strict": {"check": ["BAG"], "uncertain": ["CUP", "PEN"]},
            "witness": {"check": ["BAG", "PEN"], "uncertain": ["CUP", "PEN"]},
            "restored": {"check": ["BAG", "CUP", "PEN"], "uncertain": []},
            "recovered_slots": [1, 2],
            "sent": 0,
            "orders": 0,
        }:
            raise ValueError("Incorrect simulated repairs")
    return {
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "demo": report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_mutually_exclusive_group()
    sub.add_argument("--write", action="store_true")
    sub.add_argument("--verify", action="store_true")
    opts = parser.parse_args()
    data = OUT.read_bytes() if opts.verify else package()
    report = check(data)
    if opts.write:
        if OUT.resolve() != OUT:
            raise ValueError("Unexpected output")
        OUT.parent.mkdir(exist_ok=True)
        if not OUT.is_file() or data != OUT.read_bytes():
            with tempfile.TemporaryDirectory(dir=OUT.parent) as tmp:
                staged = Path(tmp) / OUT.name
                staged.write_bytes(data)
                staged.replace(OUT)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
