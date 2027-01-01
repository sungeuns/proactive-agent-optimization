"""Read one local public offer or compare two versions of a simulated sale."""

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGIN = HERE / "origin.py"
if not ORIGIN.exists() and HERE.parts[-2:] == ("examples", "renew-bridge"):
    ORIGIN = HERE.parents[1] / "tools" / "offerwatch_renew_bridge_origin.py"

USAGE = """실행 방법
  python3 -I -B -S try.py
  python3 -I -B -S try.py inspect < notice.json
  python3 -I -B -S try.py inspect html < notice.html
  python3 -I -B -S try.py inspect json < notice.json
inspect는 공개 공지 한 건만 표준 입력으로 읽습니다. 고객 정보는 넣지 마세요.
모든 처리는 기기 안에서 끝납니다. 실제 발송이나 주문은 없습니다."""

CEILING = 100_000
MINIMUM_MS = 1_200


def assess(offer, joined, at, consent):
    """Demonstrate a local price condition. No cart, screen or real user."""
    _, start, total, _ = offer["record"]
    prior = offer["prior"]
    if not consent:
        return False, "동의 철회로 차단"
    if at >= offer["end"]:
        return False, "마감 시각에 도달해 차단"
    if start > at or joined >= start:
        return False, "관심 등록 후 시작된 유효한 할인인지 확인할 수 없음"
    if prior is None:
        return False, "직전 가격이 없어 상한 초과 시간을 확인할 수 없음"
    if not total <= CEILING < prior[2]:
        return False, "상한을 넘던 가격이 상한 이하로 내려온 경우가 아님"
    held = start - max(joined, prior[1])
    if held < MINIMUM_MS:
        return False, f"등록 후 {held:,}ms만 인정되어 유지 시간 부족"
    return True, f"등록 후 {held:,}ms 동안 상한을 초과한 뒤 가격 하락"


def demo(render, parse):
    prior = [1, 1_798_627_775_068, 105000, 1]
    current = [2, 1_798_627_776_728, 100000, 1]
    end = 1_798_627_781_000
    print("Demo RP-01 · 모의 시각 · 실제 발송과 주문 없음")
    print("같은 할인 한 건을 두 형식으로 공개합니다.")
    for fmt in ("html", "json"):
        raw = render(current, prior, end, fmt)
        full = parse(raw, fmt)
        single = parse(render(current, None, end, fmt), fmt)
        if full != {"record": current, "prior": prior, "end": end} or single != (
            full | {"prior": None}
        ):
            raise SystemExit("두 공지의 가격 또는 시각을 다시 확인해 주세요.")
        print(f"\n{fmt.upper()} · {len(raw)}바이트")
        print(raw.decode("utf-8"))

    joined, at = prior[1], current[1] + 100
    print(
        f"\n비서의 모의 조건 · 배송 포함 상한 {CEILING:,}원 · 등록 후 {MINIMUM_MS:,}ms(1.2초) 이상 상한 초과"
    )
    print(f"정상가 적용 때 관심 등록 · 배송 포함 {prior[2]:,}원 → {current[2]:,}원")
    cases = (
        ("현재 가격만 수신", single, joined, at, True, False),
        ("직전 가격 복구", full, joined, at, True, True),
        ("600ms 늦게 등록", full, joined + 600, at, True, False),
        ("마감 시각에 확인", full, joined, end, True, False),
        ("동의 철회 후 확인", full, joined, at, False, False),
    )
    for label, offer, registered, observed, consent, expected in cases:
        allowed, reason = assess(offer, registered, observed, consent)
        if allowed is not expected:
            raise SystemExit("모의 조건 판정에 실패했습니다.")
        print(f"{label} · 후보 {int(allowed)}건 · {reason}")
    print("각 줄은 같은 할인의 독립된 가정입니다. 두 형식의 판독 결과는 같습니다.")
    print("후보 판정만 합니다. 실제 장바구니, 화면 표시와 읽음은 확인하지 않습니다.")


def inspect(parse, fmt):
    # Permit one terminal line ending in addition to the 1,024-byte public body.
    try:
        raw = sys.stdin.buffer.read(1027)
        if raw.endswith(b"\r\n"):
            raw = raw[:-2]
        else:
            raw = raw.removesuffix(b"\n")
        fmt = fmt or ("html" if raw.startswith(b"<") else "json")
        offer = parse(raw, fmt)
    except (OSError, ValueError):
        raise SystemExit(
            "판독 실패 · 이 실습의 UTF-8 공개 공지 한 건만 입력하세요. 본문 상한은 1,024바이트입니다."
        ) from None
    seq, start, total, _ = offer["record"]
    prior = offer["prior"]
    print(f"공개 공지 판독 · {fmt.upper()} · Demo RP-01 · 배송지 63122")
    print(f"순번 {seq} · 배송 포함 {total:,}원 · 재고 있음")
    print(f"Unix 밀리초 기준 · 적용 {start} · 마감 {offer['end']}")
    if prior is None:
        print("직전 가격 없음 · 유지 시간 확인 불가")
    else:
        print(
            f"직전 {prior[2]:,}원 · 가격 유지 {start - prior[1]:,}ms · 관심 등록 시각 미반영"
        )
    print(
        "본문 판독만 합니다. 출처와 현재 유효성, 알림 후보와 화면 표시는 확인하지 않습니다. 실제 발송 없음"
    )


def main(args):
    if args in (["-h"], ["--help"]):
        print(USAGE)
        return
    if args not in ([], ["inspect"], ["inspect", "html"], ["inspect", "json"]):
        raise SystemExit(USAGE)
    if not ORIGIN.is_file():
        raise SystemExit("판독기가 없습니다. ZIP 전체를 같은 폴더에 풀어 주세요.")
    origin = runpy.run_path(str(ORIGIN))
    if args:
        inspect(origin["parse"], args[1] if len(args) == 2 else None)
    else:
        demo(origin["render"], origin["parse"])


if __name__ == "__main__":
    main(sys.argv[1:])
