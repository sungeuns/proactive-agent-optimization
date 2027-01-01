"""Self-contained public history demo, agent selector and optional MCP server."""

import argparse
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from .catch_renew_delivery_kit import ROOT, _zip

OUT = ROOT / "artifacts/OfferWatch-Lookup.zip"
NAMES = (
    "docs/renew-lookup.ko.html",
    "pilot/renew-lookup.ko.md",
    "examples/renew-calendar/shift.csv",
    "tools/offerwatch_renew_lookup.py",
    "tools/offerwatch_renew_lookup_mcp.py",
    "tools/offerwatch_renew_calendar.py",
    "tools/offerwatch_catch_origin_mcp.py",
    "tools/offerwatch_catch_bridge.py",
)
MAIN = b"""import sys

if sys.argv[1:2]==["mcp"]:
    from tools.offerwatch_renew_lookup_mcp import main
    raise SystemExit(main(sys.argv[2:]))
if sys.argv[1:]==["pack"]:
    from tools.offerwatch_renew_calendar import main
    sys.argv[1]="--pack"
else:
    from tools.offerwatch_renew_lookup import main
raise SystemExit(main())
"""
INTRO = """# 재할인 조회 실습

압축을 풀고 [실습 화면](docs/renew-lookup.ko.html)을 브라우저에서 연다. 세 가지 예시에서 한 상품씩 읽는 경우와 여러 상품을 번갈아 읽는 경우를 비교한다. 인터넷이나 설치는 필요 없다.

[실행 안내](pilot/renew-lookup.ko.md)에는 내 CSV 사용법과 Python 명령, 로컬 MCP 연결 방법이 있다. 명령행 실습을 하려면 내려받은 ZIP 원본도 보관한다. 파일에서 추가 확인 대상을 고르는 실험이다. 실제 주문과 알림 전송은 없다.
"""


def package():
    files = {
        "__main__.py": MAIN,
        "tools/__init__.py": b"",
        "시작.ko.md": INTRO.encode(),
    }
    for name in NAMES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Unexpected input path")
        files[name] = path.read_bytes()
    return _zip(files)


def verify(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.testzip() is not None:
            raise ValueError("Invalid archive")
        sample = z.read("examples/renew-calendar/shift.csv")
    with tempfile.TemporaryDirectory() as tmp:
        name = Path(tmp) / OUT.name
        name.write_bytes(data)

        def trial(args, raw):
            return subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(name), *args],
                input=raw,
                cwd=tmp,
                capture_output=True,
                check=True,
                timeout=10,
            ).stdout

        full = json.loads(trial([], sample))
        packet = trial(["pack"], sample)
        private = json.loads(
            trial(
                ["--since-ms", "1767225600100", "--watch", "PEN", "--watch", "CUP"],
                packet,
            )
        )
        if full["seller"]["check"] != ["BAG", "BOX", "PEN"] or private["check"] != [
            "PEN"
        ]:
            raise ValueError("Price history mismatch")
        (Path(tmp) / "history.csv").write_bytes(sample)
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "clientInfo": {"name": "example", "version": "1"},
                    "capabilities": {},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "resources/read",
                "params": {"uri": "offerwatch://local/regular-prices"},
            },
        ]
        lines = trial(
            ["mcp", "history.csv"],
            "".join(json.dumps(row) + "\n" for row in requests).encode(),
        ).splitlines()
        if (
            len(lines) != 2
            or json.loads(lines[1])["result"]["contents"][0]["text"].encode() != packet
        ):
            raise ValueError("MCP mismatch")
    return {
        "name": OUT.name,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def write(data):
    if OUT.resolve() != OUT:
        raise ValueError("Unexpected output")
    OUT.parent.mkdir(exist_ok=True)
    if OUT.exists() and OUT.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=OUT.parent, delete=False) as f:
        f.write(data)
    stage = Path(f.name)
    stage.chmod(0o644)
    stage.replace(OUT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    data = package()
    result = verify(data)
    if parser.parse_args().write:
        write(data)
    print(json.dumps(result, sort_keys=True))
