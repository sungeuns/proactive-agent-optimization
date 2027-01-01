"""Claude Code의 오프라인 MCP 연결만 검증한다. 모델 턴은 시작하지 않는다.

python3 -I -B optional/lantern_latch_pulse_confirm_claude.py
빈 임시 홈에만 등록하고 mcp list와 mcp get으로 연결과 목록을 확인한다.
도구 호출, 실제 화면의 승인 동작 및 사용자에게 전달된 알림은 측정하지 않는다.

https://code.claude.com/docs/en/mcp#elicitation-modes-claude-code-declares
"""

import hashlib
import inspect
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

NAME = "OfferWatch-Assistant.zip"


def _observe():
    """두 방향으로 원문을 그대로 전달하고 연결과 도구 목록 정보만 기록한다."""
    import json
    import subprocess
    import sys
    import threading

    server = subprocess.Popen(
        [
            "/usr/bin/python3",
            "-I",
            "-B",
            "/tmp/work/OfferWatch-Assistant.zip",
            "serve",
            "--sample",
            "--lang",
            "ko",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    listing_ids = set()

    def record(event):
        with open("/tmp/events", "a") as output:
            print(json.dumps(event), file=output)

    def replies():
        for response in server.stdout:
            message = json.loads(response)
            if message.get("id") in listing_ids:
                tools = message.get("result", {}).get("tools", [])
                assert (
                    len(tools) == 1 and tools[0]["name"] == "check_saved_price_alerts"
                )
                assert tools[0]["annotations"]["readOnlyHint"] is True
                record({"tools": len(tools), "read_only": True})
            sys.stdout.buffer.write(response)
            sys.stdout.buffer.flush()

    pump = threading.Thread(target=replies)
    pump.start()
    for raw in sys.stdin.buffer:
        msg = json.loads(raw)
        method = msg.get("method")
        if method in (
            "initialize",
            "server/discover",
            "notifications/initialized",
            "tools/list",
            "tools/call",
        ):
            event = {"method": method}
            if method in ("initialize", "server/discover"):
                p = msg["params"]
                meta = p.get("_meta", {})
                prefix = "io.modelcontextprotocol/"
                version = p.get("protocolVersion", meta.get(prefix + "protocolVersion"))
                caps = p.get(
                    "capabilities", meta.get(prefix + "clientCapabilities", {})
                )
                e = caps.get("elicitation")
                event.update(
                    protocol=version
                    if version in ("2025-11-25", "2026-07-28")
                    else "other",
                    elicitation=isinstance(e, dict),
                    form=isinstance(e, dict)
                    and (not e or isinstance(e.get("form"), dict)),
                    url=isinstance(e, dict) and isinstance(e.get("url"), dict),
                )
            if method == "tools/list":
                listing_ids.add(msg["id"])
            record(event)
        server.stdin.write(raw)
        server.stdin.flush()
    server.stdin.close()
    server.wait(timeout=2)
    pump.join(timeout=1)


def _inside():
    import json
    import os
    import socket
    import subprocess
    from pathlib import Path

    os.umask(0o077)
    assert [i for _, i in socket.if_nameindex()] == ["lo"]
    assert all(not Path(p).exists() for p in ("/home", "/root", "/etc"))
    assert not any(Path("/tmp/home").iterdir())
    assert Path.cwd() == Path("/tmp/work")
    assert not os.access("OfferWatch-Assistant.zip", os.W_OK)
    assert not os.access(".", os.W_OK)
    tap = Path("/tmp/observe.py")
    tap.write_text(globals()["OBSERVER"])
    tap.chmod(0o400)

    def cli(*args):
        result = subprocess.run(
            ["/lab/claude", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=12,
            check=False,
        )
        assert result.returncode == 0
        return result.stdout

    assert cli("--version").split()[0] == b"2.1.322"
    added = cli(
        "mcp",
        "add",
        "--scope",
        "user",
        "--transport",
        "stdio",
        "offerwatch",
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        str(tap),
    )
    assert b"Added" in added
    rows = []
    for action in [("list",), ("get", "offerwatch")]:
        Path("/tmp/events").write_text("")
        out = cli("mcp", *action)
        assert b"Connected" in out and b"offerwatch" in out
        events = [
            json.loads(line) for line in Path("/tmp/events").read_text().splitlines()
        ]
        assert events == [
            {
                "method": "server/discover",
                "protocol": "2026-07-28",
                "elicitation": True,
                "form": True,
                "url": True,
            },
            {"method": "tools/list"},
            {"tools": 1, "read_only": True},
        ]
        rows.append({"action": action[0], "connected": True, "events": events})
    print(
        json.dumps(
            {
                "host": "Claude Code 2.1.322",
                "interfaces": ["lo"],
                "model_turns": 0,
                "checks": rows,
            }
        )
    )


def measure():
    root = Path(__file__).resolve().parents[1]
    zipfile = root / "artifacts" / NAME
    if not zipfile.exists():
        zipfile = root / NAME
    executable = shutil.which("claude")
    if not executable:
        raise FileNotFoundError("Claude Code 실행 파일이 없습니다.")
    binary = Path(executable).resolve(strict=True)
    if not binary.is_file() or not zipfile.is_file():
        raise ValueError("실행 파일과 표본 ZIP을 확인하세요.")
    worker = (
        "OBSERVER="
        + repr(inspect.getsource(_observe) + "\n_observe()")
        + "\n"
        + inspect.getsource(_inside)
        + "\n_inside()"
    )
    with tempfile.TemporaryDirectory() as d:
        staged = Path(d) / NAME
        shutil.copyfile(zipfile, staged)
        staged.chmod(0o400)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        # fmt: off
        cmd = [
            "/usr/bin/bwrap", "--die-with-parent", "--new-session",
            "--unshare-net", "--unshare-pid", "--unshare-ipc",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--symlink", "usr/bin", "/bin", "--dir", "/tmp/home", "--tmpfs", "/tmp/work",
            "--ro-bind", binary, "/lab/claude",
            "--ro-bind", staged, "/tmp/work/" + NAME,
            "--remount-ro", "/tmp/work", "--chdir", "/tmp/work",
            "--clearenv", "--setenv", "HOME", "/tmp/home",
            "--setenv", "PATH", "/lab:/usr/bin", "--setenv", "LANG", "C.UTF-8",
            "--", "/usr/bin/python3", "-I", "-B", "-c", worker,
        ]
        # fmt: on
        result = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=40,
            check=False,
        )
        if result.returncode:
            raise RuntimeError("격리 환경 또는 연결 검증 실패")
        return dict(sha256=digest, **json.loads(result.stdout))


if __name__ == "__main__":
    print(json.dumps(measure(), sort_keys=True, indent=2))
