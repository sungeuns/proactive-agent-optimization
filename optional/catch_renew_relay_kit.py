"""Reproducible local merchant and agent example with offline decision screens."""

import argparse
import hashlib
import inspect
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from .catch_renew_delivery_kit import ROOT, _zip

OUT = ROOT / "artifacts/OfferWatch-Relay.zip"
TRAFFIC = ROOT / "results/measured/catch-renew-relay-cost.json"
TRAFFIC_SHA = "dfd840d491037d351785358a81e622155ff1878fd4d1080b506e73d890f1ed7d"
FILES = (
    "tools/offerwatch_renew_calendar.py",
    "tools/offerwatch_renew_digest.py",
    "tools/offerwatch_renew_reserve.py",
    "tools/offerwatch_renew_page.py",
    "tools/offerwatch_renew_cart.py",
    "examples/renew-calendar/shift.csv",
    "examples/renew-relay/shop.ko.html",
    "examples/renew-relay/screens.csv",
    "docs/renew-audit.ko.html",
    "docs/renew-cohort.ko.html",
    "docs/renew-fallback.ko.html",
    "docs/renew-factor.ko.html",
    "docs/renew-notice.ko.html",
    "tools/offerwatch_renew_wake.js",
    "examples/renew-relay/wake.cjs",
    "docs/renew-wake.ko.html",
    "docs/renew-quote.ko.html",
    "pilot/renew-wake.ko.md",
    "docs/renew-shelf.ko.html",
    "docs/renew-native.ko.html",
    "pilot/renew-page.ko.md",
    "pilot/renew-audit.ko.md",
    "pilot/renew-relay.ko.md",
)


def traffic_inputs():
    """Keep only public byte counts and the number of private candidate occurrences."""
    raw = TRAFFIC.read_bytes()
    if hashlib.sha256(raw).hexdigest() != TRAFFIC_SHA:
        raise ValueError("Unexpected public transfer ledger")
    rows = json.loads(raw)["rows"]
    totals = []
    for size in (1, 10, 100):
        pair = [
            [r for r in rows if r["profiles"] == size and r["mode"] == mode]
            for mode in ("revalidate", "shared")
        ]
        for left, right in zip(*pair, strict=True):
            if any(left[k] != right[k] for k in ("case", "candidates", "outcomes")):
                raise ValueError("Mismatched comparison")
        count = sum(r["candidates"] for r in pair[0])
        totals.append((size, count, *(sum(r["bytes"] for r in arm) for arm in pair)))
    return totals


def application(traffic):
    import json
    import sys
    import zipfile

    from tools import offerwatch_renew_digest as app
    from tools.offerwatch_renew_reserve import reserve

    def unique(pairs):
        obj = dict(pairs)
        app.check(len(obj) == len(pairs))
        return obj

    def get_input():
        raw = sys.stdin.buffer.read(app.cal.LIMIT + 1)
        app.check(len(raw) <= app.cal.LIMIT)
        return raw

    try:
        action = sys.argv[1:]
        if action[:1] in (["page"], ["read-page"], ["review-page"]):
            from tools import offerwatch_renew_page

            return offerwatch_renew_page.main()
        if action == ["demo"]:
            with zipfile.ZipFile(sys.argv[0]) as kit:
                raw = kit.read("examples/renew-calendar/shift.csv")
            a, b, rows = json.loads(app.cal.pack(raw))
            sample = [a, b, [r[:3] for r in rows]]
            store = "shop"
            active = app.publish(raw, store=store)
            latest = app.publish(raw, store=store, latest=True)
            private = {r[0]: [1767225600100, 100000] for r in rows}
            options = {
                "sample": sample,
                "store": store,
                "now": b,
                "until": b + 10000,
                "consent": True,
                "limit": 4,
            }

            def review(body, watches, only=False):
                return app.review(body, **options, watches=watches, latest=only)[
                    "check"
                ]

            out = {
                "latest": review(latest, private, True),
                "active": review(active, private),
                "after_late_registration": review(
                    active, {s: [1767916800100, cap] for s, (_, cap) in private.items()}
                ),
                "low_cap": review(
                    active, {s: [t, 90000] for s, (t, _) in private.items()}
                ),
                "sent": 0,
                "orders": 0,
            }
            result = app.encode(out)
        elif len(action) == 2 and action[0] == "review-cart":
            from tools.offerwatch_renew_cart import candidate_checks

            fields = json.loads(get_input().decode("utf-8"), object_pairs_hook=unique)
            app.check(type(fields) is list and len(fields) == 8)
            result = app.encode(candidate_checks(*fields, store=action[1]))
        elif action == ["reserve"]:
            fields = json.loads(get_input().decode("utf-8"), object_pairs_hook=unique)
            app.check(type(fields) is list and len(fields) == 8)
            result = app.encode(reserve(*fields))
        elif len(action) == 2 and action[0] == "plan-cost":
            arg = action[1]
            app.check(1 <= len(arg) <= 9 and arg.isascii() and arg.isdecimal())
            cost = int(arg)
            rows = []
            for size, count, before, after in traffic:
                private = count * cost
                ceiling = (before - 10 * after) // (9 * count)
                rows.append(
                    {
                        "agents": size,
                        "candidate_occurrences": count,
                        "revalidated_plus_private": before + private,
                        "shared_plus_private": after + private,
                        "factor": round((before + private) / (after + private), 5),
                        "max_bytes_each_for_10x": ceiling if ceiling >= 0 else None,
                    }
                )
            result = app.encode(
                {"assumed_bytes_per_occurrence": cost, "scenarios": rows}
            )
        elif len(action) == 2 and action[0] in ("publish", "compare-last"):
            result = app.publish(
                get_input(), store=action[1], latest=action[0] == "compare-last"
            )
        elif len(action) == 2 and action[0] == "review":
            value = json.loads(get_input().decode("utf-8"), object_pairs_hook=unique)
            app.check(type(value) is list and len(value) == 7)
            body, sample, watches, now, until, consent, limit = value
            result = app.encode(
                app.review(
                    app.encode(body),
                    store=action[1],
                    sample=sample,
                    watches=watches,
                    now=now,
                    until=until,
                    consent=consent,
                    limit=limit,
                )
            )
        else:
            raise ValueError
        sys.stdout.buffer.write(result + b"\n")
    except (TypeError, ValueError, OverflowError, RecursionError):
        print('{"status":"hold"}')
        raise SystemExit(2) from None


def files():
    intro = """# OfferWatch

[알림에 실제로 보인 상품](docs/renew-shelf.ko.html)에서 5개를 나열할 때와 줄여 쓸 때의 차이를 비교하세요. 매장 개발자는 [배송비 확인에 든 서버 비용](docs/renew-native.ko.html)에서 매장 내부 통신량과 처리 시간을 따로 살펴볼 수 있습니다. 오프라인 확장 실습은 별도 파일 OfferWatch-Shelf.zip에 있습니다.

**처음이라면 [멈춘 비서가 돌아온 뒤의 알림](docs/renew-wake.ko.html)을 먼저 열어 보세요.** 행사 시작 시각을 일괄 변경하면 어떤 상품이 잘못 포함되는지 비교할 수 있습니다. [판매자와 비서 개발자의 단품 견적 실습](pilot/renew-wake.ko.md)과 [전송량 비교](docs/renew-quote.ko.html)도 함께 들어 있습니다.

1. [격리한 매장 실험 24쌍](docs/renew-audit.ko.html)을 브라우저로 열어 보세요. [내 기록을 비교하는 법](pilot/renew-audit.ko.md)도 있습니다.
2. [몇 개의 비서가 가격표를 함께 읽을 때 유리한가](docs/renew-cohort.ko.html)에서 목록 크기와 대기 시간을 바꿔 보세요.
3. [연동 예제](pilot/renew-relay.ko.md)에서 판매자용 공개 가격표와 두 비서의 서로 다른 선택을 확인하세요.
4. 개인별 재확인에 드는 바이트를 바꿔 보려면 같은 예제의 `plan-cost`를 실행하세요.
5. [신호가 끊겼을 때의 세 가지 매장 표본](docs/renew-fallback.ko.html)에서 기존 예약을 얼마나 지키는지 확인하고 연동 예제의 `reserve`를 실행하세요.
6. [탭을 닫은 뒤 등록된 알림](docs/renew-notice.ko.html)에서 HTML과 JSON-LD를 비교하고 [상품 페이지 예시](examples/renew-relay/shop.ko.html)를 연 뒤 [가격표를 직접 발행](pilot/renew-page.ko.md)해 보세요.
7. [이력 제공과 확인 시각의 영향](docs/renew-factor.ko.html)을 살펴보고 연동 예제의 `review-cart`로 배송비를 먼저 대조해 보세요.

HTML은 압축을 푼 뒤 오프라인으로 열 수 있습니다. 명령행 예제는 ZIP 원본을 사용합니다. 실제 계정, 주문, 알림 전송이 없습니다.
"""
    return {
        **{name: (ROOT / name).read_bytes() for name in FILES},
        "시작.md": intro.encode(),
        "tools/__init__.py": b"",
        "__main__.py": (
            inspect.getsource(application) + f"\napplication({traffic_inputs()!r})\n"
        ).encode(),
    }


def package():
    return _zip(files())


def check(data):
    expected = files()
    with zipfile.ZipFile(io.BytesIO(data)) as kit:
        if sorted(kit.namelist()) != sorted(expected) or any(
            kit.read(k) != v for k, v in expected.items()
        ):
            raise ValueError("Unexpected kit")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / OUT.name
        dest.write_bytes(data)
        result = json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-B", str(dest), "demo"], cwd=tmp, timeout=8
            )
        )
        if result != {
            "latest": ["BOX"],
            "active": ["BAG", "BOX", "PEN"],
            "after_late_registration": ["BOX"],
            "low_cap": [],
            "sent": 0,
            "orders": 0,
        }:
            raise ValueError("Unexpected trial")
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "demo": result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--write", action="store_true")
    commands.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes() if args.verify else package()
    report = check(raw)
    if args.write:
        if OUT.resolve() != OUT:
            raise ValueError("Unexpected path")
        OUT.parent.mkdir(exist_ok=True)
        if not OUT.is_file() or raw != OUT.read_bytes():
            with tempfile.TemporaryDirectory(dir=OUT.parent) as tmp:
                staged = Path(tmp) / OUT.name
                staged.write_bytes(raw)
                staged.replace(OUT)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
