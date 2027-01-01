"""Build a local CSV reviewer and a reproducible kit with a Node counterpart."""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

from .catch_renew_delivery_kit import _zip

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/OfferWatch-InboxReplay.zip"
UI = ROOT / "docs/renew-inbox.ko.html"
SCRIPTS = [f"tools/offerwatch_renew_{k}.js" for k in ("wake", "saves", "inbox")]
FILES = [
    *SCRIPTS,
    "tools/offerwatch_renew_inbox.cjs",
    "examples/renew-inbox/shop.csv",
    "examples/renew-inbox/watch.csv",
    "examples/renew-inbox/public.json",
    "tests/renew-inbox-agent.cjs",
    "docs/renew-saves.ko.html",
    "pilot/renew-inbox.ko.md",
]


def source(name):
    p = ROOT / name
    if not p.is_file() or p.resolve() != p:
        raise ValueError(name)
    return p.read_bytes()


def screen():
    def fixture(n):
        s = source(f"examples/renew-inbox/{n}.csv").decode()
        return json.dumps(s, ensure_ascii=True).replace("<", r"\u003c")

    code = {
        "LIBRARY": "\n".join(source(k).decode() for k in SCRIPTS),
        "EXAMPLES": f"const exampleShop={fixture('shop')},examplePrivate={fixture('watch')};",
        "INTERFACE": source("examples/renew-inbox/ui.js").decode(),
    }
    template = source("examples/renew-inbox/template.html").decode()
    for marker, script in code.items():
        key = "/* " + marker + " */"
        if template.count(key) != 1 or "</script" in script.lower():
            raise ValueError(marker)
        template = template.replace(key, script)
    return template.encode()


def build():
    intro = """# 오퍼워치에서 같은 할인을 두 번 알리지 않으려면

[다시 알릴 상품 고르기](docs/renew-inbox.ko.html)에서 **보정분 적용**을 누르세요. 2개였던 후보가 5개로 늘어납니다.
하단의 예시를 내 원화 가격표와 관심 상품 CSV로 바꿔 보세요. 판매자 파일과 비서의 개인 조건은 분리됩니다.

[매장에서 확인한 알림](docs/renew-saves.ko.html)에서 상품마다 마지막 알림 뒤 정상가를 확인했을 때의 차이를 볼 수 있습니다.
두 화면 모두 오프라인에서 실행됩니다. 실제 알림을 보내거나 주문하지 않습니다.

[판매자와 비서 실습 가이드](pilot/renew-inbox.ko.md)에는 파일 형식과 Node.js 실행 예제가 있습니다.
"""
    files = {k: source(k) for k in FILES}
    files["시작.md"] = intro.encode()
    files["docs/renew-inbox.ko.html"] = screen()
    return _zip(files)


def verify(raw):
    if raw != build() or UI.read_bytes() != screen():
        raise ValueError("Compare checked-in sources")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.namelist()) != len(FILES) + 2 or z.testzip() is not None:
            raise ValueError("Invalid kit")
    return hashlib.sha256(raw).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    data = OUT.read_bytes() if args.verify else build()
    if args.write:
        UI.write_bytes(screen())
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(data)
        data = OUT.read_bytes()
    print(OUT.name, len(data), verify(data))
