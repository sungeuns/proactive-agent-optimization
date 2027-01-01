"""격리된 Codex 앱 서버에서 표본 도구의 등록과 명시적 호출만 검사한다.

python3 -I -B optional/lantern_latch_pulse_assistant_host.py
실제 홈, 모델 턴, 계정, 외부 네트워크를 사용하지 않는다.
빈 설정에 등록한 표본의 도구 목록과 직접 호출 한 건을 검증한다.
모델의 선택, 프롬프트 메뉴 노출, 사용자에게 전달된 알림은 측정하지 않는다.
https://developers.openai.com/codex/app-server/
"""

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Assistant.zip"
WORKER = r'''
import json, os, socket, subprocess
from pathlib import Path

os.umask(0o077)
interfaces = [name for _, name in socket.if_nameindex()]
assert interfaces == ["lo"]
assert all(not Path(p).exists() for p in ["/home", "/root", "/etc"])
assert Path.cwd() == Path("/tmp/work")
assert not any(Path("/tmp/home").iterdir())
home = Path("/tmp/config")
assert not any(home.iterdir())
assert not os.access("OfferWatch-Assistant.zip", os.W_OK)
assert not os.access(".", os.W_OK)
(home / "config.toml").write_text("""
check_for_update_on_startup = false
[analytics]
enabled = false
[mcp_servers.offerwatch]
command = "/usr/bin/python3"
args = ["-I", "-B", "/tmp/work/OfferWatch-Assistant.zip", "serve", "--sample", "--lang", "ko"]
""")
version = subprocess.check_output(["/lab/codex", "--version"], stderr=subprocess.DEVNULL)
assert version.strip() == b"codex-cli 0.159.0"
proc = subprocess.Popen(["/lab/codex", "app-server"], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
def send(msg):
    proc.stdin.write(json.dumps(msg).encode() + b"\n")
    proc.stdin.flush()

def call(i, method, **params):
    send({"id": i, "method": method, "params": params})
    for _ in range(128):
        raw = proc.stdout.readline(1 << 20)
        assert raw.endswith(b"\n")
        msg = json.loads(raw)
        if "method" in msg:
            assert "id" not in msg
            continue
        assert msg["id"] == i
        if "error" in msg:
            raise RuntimeError((method, int(msg["error"]["code"])))
        return msg["result"]
    raise RuntimeError("Too many notifications")

try:
    call(0, "initialize", clientInfo={"name": "offerwatch_lab", "version": "1"})
    send({"method": "initialized", "params": {}})
    server, name = "offerwatch", "check_saved_price_alerts"
    listing = call(1, "mcpServerStatus/list", serverName=server, detail="toolsAndAuthOnly")
    assert [obj["name"] for obj in listing["data"]] == [server]
    row = listing["data"][0]
    assert list(row["tools"]) == [name]
    tool = row["tools"][name]
    assert tool["annotations"]["readOnlyHint"] is True
    assert tool["inputSchema"]["additionalProperties"] is False
    assert tool["inputSchema"].get("properties", {}) == {}
    # A thread ID is required for a direct tool call. Never submit a model turn.
    result = call(2, "thread/start", cwd="/tmp/work", ephemeral=True, sandbox="read-only")
    thread = result["thread"]
    assert not thread.get("turns")
    response = call(3, "mcpServer/tool/call", threadId=thread["id"], server=server,
                    tool=name, arguments={})
    expected = {"status": "needs_verification", "sample": True, "may_display": False}
    assert response["isError"] is False and response["structuredContent"] == expected
    text, = response["content"]
    assert text["type"] == "text" and json.loads(text["text"]) == expected
    print(json.dumps(dict(host=version.decode().strip(), interfaces=interfaces,
                          tools=1, explicit_calls=1, model_turns=0, **expected)))
finally:
    proc.stdin.close()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)
'''


def measure():
    # Rebuild the isolated historical fixture. The current ZIP requires a form.
    import sys

    sys.path.insert(0, str(ROOT))
    from optional.lantern_latch_pulse_assistant_kit import baseline

    executable = shutil.which("codex")
    if not executable:
        raise FileNotFoundError("Codex CLI를 찾을 수 없습니다.")
    codex = Path(executable).resolve(strict=True)
    if not codex.is_file():
        raise ValueError("Codex 실행 파일과 배포 ZIP을 확인하세요.")
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / NAME
        staged.write_bytes(baseline())
        if (
            hashlib.sha256(staged.read_bytes()).hexdigest()
            != "e957f525223c748acfc3c500d124189ed93a0e7ef7834a470cdf2ff185def729"
        ):
            raise ValueError("Historical fixture mismatch")
        staged.chmod(0o400)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        cmd = [
            "/usr/bin/bwrap",
            "--die-with-parent",
            "--new-session",
            "--unshare-net",
            "--unshare-pid",
            "--unshare-ipc",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--symlink",
            "usr/bin",
            "/bin",
            "--dir",
            "/tmp/home",
            "--dir",
            "/tmp/config",
            "--tmpfs",
            "/tmp/work",
            "--ro-bind",
            codex,
            "/lab/codex",
            "--ro-bind",
            staged,
            "/tmp/work/" + NAME,
            "--remount-ro",
            "/tmp/work",
            "--chdir",
            "/tmp/work",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp/home",
            "--setenv",
            "CODEX_HOME",
            "/tmp/config",
            "--setenv",
            "PATH",
            "/lab:/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/usr/bin/python3",
            "-I",
            "-B",
            "-c",
            WORKER,
        ]
        run = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=35,
            check=False,
        )
        if run.returncode:
            raise RuntimeError("격리 환경 또는 MCP 검증 실패")
        return dict(sha256=digest, **json.loads(run.stdout))


if __name__ == "__main__":
    print(json.dumps(measure(), sort_keys=True, indent=2))
