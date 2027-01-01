"""Bundle offline diagnostics and the local candidate reader, without a gateway."""

import argparse
import hashlib
import io
import zipfile

from . import catch_renew_command as trial
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import SCRIPTS, source

OUT = trial.ROOT / "artifacts/OfferWatch-Restart.zip"
FILES = [
    *SCRIPTS,
    "tools/offerwatch_renew_inbox.cjs",
    "tools/offerwatch_renew_command.cjs",
    "tests/renew-command-agent.cjs",
    "tests/renew-command-browser.cjs",
    "examples/renew-inbox/watch.csv",
    "examples/renew-inbox/public.json",
    "examples/renew-inbox/shop.csv",
    "pilot/renew-command.ko.md",
    "results/measured/catch-renew-command.json",
    *[f"docs/renew-{n}.ko.html" for n in ("command", "hook", "cursor", "inbox")],
]
START = """# 비서가 다시 켜지면 재할인을 놓칠까?

[처음 10분](pilot/renew-command.ko.md)을 읽거나 다음 파일을 브라우저에서 여세요. 인터넷 연결과 계정은 필요하지 않습니다.

1. [매장 웹훅](docs/renew-hook.ko.html)에서 정상가 관측값이 기존 자료에도 있는지 비교합니다.
2. [짧은 판](docs/renew-command.ko.html)에서 가격표의 유효기간을 바꿔 보세요.
3. [수신함](docs/renew-cursor.ko.html)에서 응답이 사라질 때를 골라 봅니다.
4. [가격표 대조](docs/renew-inbox.ko.html)에서 가상의 관심 목록으로 선택을 확인합니다.

실험별 화면과 간단한 로컬 명령 예시입니다. 판매자 설정을 바꾸지 않고, 실제 알림 발송이나 결제도 없습니다.
"""


def build():
    trial.audit(trial.read())
    return _zip({"시작.ko.md": START.encode(), **{k: source(k) for k in FILES}})


def verify(raw):
    if raw != build():
        raise ValueError("Bundle mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.testzip() is not None:
            raise ValueError("Invalid archive")
    return hashlib.sha256(raw).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    raw = build()
    if args.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_bytes(raw)
        raw = OUT.read_bytes()
    print(OUT.name, len(raw), verify(raw))
