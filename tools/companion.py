"""Verify anonymous screen traces, or compare two synthetic shipping rules."""

import argparse
import json
import sys
import zipfile

from examples.companion.notice import choose, emit
from optional import closed_budget, closed_proof
from optional.closed_evidence import ROOT


def audit(read):
    data = closed_proof.collect(read)
    data["recovery"] = closed_budget.collect(read)
    return {name: [r["summary"] for r in runs] for name, runs in data.items()}


def example(minimum, fee):
    if any(type(v) is not int or not 0 <= v <= 150000 for v in (minimum, fee)):
        raise ValueError("0원에서 150,000원 사이 정수만 허용합니다.")
    out = []
    for before in (False, True):
        state = {
            "stock": True,
            "price": 100000,
            "price_html": "<p>UTC · 100,000원</p>",
            "terms": {"minimum": minimum, "fee": fee, "before_coupon": before},
        }
        html = emit("json", state, False)
        amount = 90000 + (0 if (100000 if before else 90000) >= minimum else fee)
        out.append(
            {
                "기준": "쿠폰 적용 전" if before else "쿠폰 적용 후",
                "모의 결제액": amount,
                "개인 확인": choose("json", 1, html) == "quote",
                "예시": html,
            }
        )
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minimum", type=int, help="모의 무료 배송 최소 금액")
    parser.add_argument("--fee", type=int, default=15000, help="모의 기본 배송비")
    opts = parser.parse_args()
    if opts.minimum is not None:
        try:
            output = example(opts.minimum, opts.fee)
        except ValueError as exc:
            parser.error(str(exc))
    elif zipfile.is_zipfile(sys.argv[0]):
        with zipfile.ZipFile(sys.argv[0]) as z:
            output = audit(z.read)
    else:
        output = audit(lambda p: (ROOT / p).read_bytes())
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
