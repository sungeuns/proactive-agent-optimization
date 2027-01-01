"""Codex 앱 서버를 통해 표본 승인과 승인 대기 중 철회를 검증한다."""

import hashlib
import inspect
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Assistant.zip"


def _inside():
    """이 함수 전체는 격리된 임시 파일 시스템에서만 실행된다."""
    import json
    import os
    import socket
    import subprocess
    import sys
    import time
    from datetime import UTC, datetime
    from pathlib import Path

    os.umask(0o077)
    interfaces = [name for _, name in socket.if_nameindex()]
    assert interfaces == ["lo"]
    assert all(not Path(p).exists() for p in ("/home", "/root", "/etc"))
    assert Path.cwd() == Path("/tmp/work")
    assert not any(Path("/tmp/home").iterdir())
    config = Path("/tmp/config")
    assert not any(config.iterdir())
    archive = Path.cwd() / "OfferWatch-Assistant.zip"
    assert not os.access(archive, os.W_OK) and not os.access(".", os.W_OK)
    version = subprocess.check_output(
        ["/lab/codex", "--version"], stderr=subprocess.DEVNULL
    )
    assert version.strip() == b"codex-cli 0.159.0"

    # 가상 판매처와 기기만 준비한다. 도구 호출은 반드시 앱 서버를 거친다.
    sys.path.insert(0, str(archive))
    from tools import lantern_latch_pulse_continuous as live

    data = Path("/tmp/lab")
    data.mkdir()
    source, device = data / "shop.db", data / "agent.db"
    now = int(time.time())

    def stamp(offset):
        return datetime.fromtimestamp(now + offset, UTC).isoformat()

    for offset, total in ((-10, 97322), (-5, 97321)):
        raw = (
            "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
            f"MYRTLE,120000 KRW,{total - 4000} KRW,{stamp(-60)}/{stamp(600)},"
            f"KR:::4000 KRW,in_stock,{stamp(offset)}\n"
        )
        live.capture(source, "Cafe", raw.encode())
        if offset == -10:
            live.enroll(device, source, "Cafe", {"MYRTLE": 97321})

    def snapshot():
        return {f.name: f.read_bytes() for f in data.iterdir()}

    settings = "check_for_update_on_startup=false\n[analytics]\nenabled=false\n"
    for server, options in (
        ("sample", ["--sample"]),
        (
            "control",
            ["--source", str(source), "--device", str(device), "--series", "Cafe"],
        ),
    ):
        args = ["-I", "-B", str(archive), "serve", *options, "--lang", "ko"]
        settings += (
            f'[mcp_servers.{server}]\ncommand="/usr/bin/python3"\n'
            f"args={json.dumps(args)}\ntool_timeout_sec=6\n"
        )
    (config / "config.toml").write_text(settings)
    proc = subprocess.Popen(
        ["/lab/codex", "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    requests, resolved = set(), set()
    thread = None

    def send(msg):
        proc.stdin.write(json.dumps(msg).encode() + b"\n")
        proc.stdin.flush()

    def call(i, method, answer=None, **params):
        send({"id": i, "method": method, "params": params})
        requested, result = None, None
        for _ in range(128):
            raw = proc.stdout.readline(1 << 20)
            assert raw.endswith(b"\n")
            msg = json.loads(raw)
            if "method" not in msg:
                assert msg["id"] == i and result is None
                result = msg["result"]
            elif "id" in msg:
                assert answer and requested is None
                assert msg["method"] == "mcpServer/elicitation/request"
                form = msg["params"]
                assert form["serverName"] == params["server"]
                assert form["threadId"] == thread and form.get("turnId") is None
                assert form["mode"] == "form" and form["message"]
                schema = form["requestedSchema"]
                assert schema["type"] == "object" and schema["required"] == ["review"]
                assert list(schema["properties"]) == ["review"]
                field = schema["properties"]["review"]
                assert field["type"] == "boolean" and field.get("default") is not True
                assert all(
                    x not in raw
                    for x in (b"MYRTLE", b"97321", b"shop.db", b"agent.db", b"/tmp/")
                )
                requested = msg["id"]
                assert requested is not None and requested not in requests
                requests.add(requested)
                answer(requested)
            elif msg["method"] == "serverRequest/resolved":
                event = msg["params"]
                assert event["threadId"] == thread and event["requestId"] == requested
                assert requested is not None and requested not in resolved
                resolved.add(requested)
            if result is not None and (answer is None or requested in resolved):
                return result
        raise RuntimeError("Unexpected app-server message sequence")

    allow = {"action": "accept", "content": {"review": True}}
    cancel = {"action": "cancel", "content": None}
    cases = [
        ("decline", {"action": "decline", "content": None}),
        ("cancel", cancel),
        ("missing", {"action": "accept"}),
        ("null", {"action": "accept", "content": None}),
        ("empty", {"action": "accept", "content": {}}),
        ("false", {"action": "accept", "content": {"review": False}}),
        ("duplicate", allow),
        ("fresh", allow),
        ("cancel_again", cancel),
        ("control", allow),
        ("withdraw", allow),
    ]
    rows = []
    try:
        call(0, "initialize", clientInfo={"name": "offerwatch_lab", "version": "1"})
        send({"method": "initialized", "params": {}})
        name = "check_saved_price_alerts"
        listing = call(
            1, "mcpServerStatus/list", serverName="sample", detail="toolsAndAuthOnly"
        )
        (row,) = listing["data"]
        assert row["name"] == "sample" and list(row["tools"]) == [name]
        tool = row["tools"][name]
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["inputSchema"]["additionalProperties"] is False
        assert tool["inputSchema"].get("properties", {}) == {}
        start = call(
            2, "thread/start", cwd="/tmp/work", ephemeral=True, sandbox="read-only"
        )
        thread = start["thread"]["id"]
        assert not start["thread"].get("turns")
        for i, (case, reply) in enumerate(cases, 3):
            sample = case not in ("control", "withdraw")
            before = snapshot()

            def answer(key, case=case, reply=reply):
                nonlocal before
                assert snapshot() == before
                if case == "withdraw":
                    assert live.withdraw(device)["status"] == "withdrawn"
                    after = snapshot()
                    assert before["shop.db"] == after["shop.db"]
                    assert before["agent.db"] != after["agent.db"]
                    before = after
                send({"id": key, "result": reply})
                if case == "duplicate":
                    send({"id": key, "result": reply})

            result = call(
                i,
                "mcpServer/tool/call",
                answer,
                threadId=thread,
                server="sample" if sample else "control",
                tool=name,
                arguments={},
            )
            assert snapshot() == before
            (text,) = result["content"]
            assert text["type"] == "text"
            if case in ("duplicate", "fresh", "control"):
                expected = {
                    "status": "needs_verification",
                    "sample": sample,
                    "may_display": False,
                }
                assert (
                    result["isError"] is False
                    and result["structuredContent"] == expected
                )
                assert json.loads(text["text"]) == expected
            else:
                assert (
                    result["isError"] is True
                    and result.get("structuredContent") is None
                )
                assert text["text"] == "Check not authorized or unavailable"
            rows.append({"case": case, "returned": not result["isError"]})
        assert len(requests) == len(rows) and requests == resolved
        print(
            json.dumps(
                {
                    "host": version.decode().strip(),
                    "interfaces": interfaces,
                    "model_turns": 0,
                    "requests": len(requests),
                    "resolved": len(resolved),
                    "sample": rows[:-2],
                    "device": rows[-2:],
                }
            )
        )
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def measure():
    source = ROOT / "artifacts" / NAME
    if not source.exists():
        source = ROOT / NAME
    executable = shutil.which("codex")
    if not executable:
        raise FileNotFoundError("Codex CLI를 찾을 수 없습니다.")
    codex = Path(executable).resolve(strict=True)
    if not codex.is_file() or not source.is_file():
        raise ValueError("Codex 실행 파일과 배포 ZIP을 확인하세요.")
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / NAME
        shutil.copyfile(source, staged)
        staged.chmod(0o400)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        # fmt: off
        cmd = [
            "/usr/bin/bwrap", "--die-with-parent", "--new-session",
            "--unshare-net", "--unshare-pid", "--unshare-ipc",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--symlink", "usr/bin", "/bin",
            "--dir", "/tmp/home", "--dir", "/tmp/config", "--tmpfs", "/tmp/work",
            "--ro-bind", codex, "/lab/codex",
            "--ro-bind", staged, "/tmp/work/" + NAME,
            "--remount-ro", "/tmp/work", "--chdir", "/tmp/work",
            "--clearenv", "--setenv", "HOME", "/tmp/home",
            "--setenv", "CODEX_HOME", "/tmp/config",
            "--setenv", "PATH", "/lab:/usr/bin", "--setenv", "LANG", "C.UTF-8",
            "--", "/usr/bin/python3", "-I", "-B", "-c", inspect.getsource(_inside) + "\n_inside()",
        ]
        # fmt: on
        run = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=35,
            check=False,
        )
        if run.returncode:
            raise RuntimeError("격리 환경 또는 승인 검증 실패")
        return dict(sha256=digest, **json.loads(run.stdout))


if __name__ == "__main__":
    print(json.dumps(measure(), sort_keys=True, indent=2))
