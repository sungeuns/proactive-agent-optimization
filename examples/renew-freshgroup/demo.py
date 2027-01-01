"""An offline public-group exercise. Does not read a local user profile."""

import runpy
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

folder = Path(__file__).resolve().parent
fg = SimpleNamespace(**runpy.run_path(str(folder / "group.py")))


def main():
    t = fg.clock()
    market = fg.Market(
        "Demo", "04524", "G1", tuple(f"P{i:02d}" for i in range(64)), t + 30000
    )
    seed = (100000,) * 3 + tuple(99000 + (i * 59) % 1001 for i in range(61))
    current = (100000, 100001, None) + seed[3:]
    saved = [fg.Quote(market, i + 1, t, seed[:-1] + (99001 + i,)) for i in range(4)]

    def trial(partition):
        barrier = Barrier(16, timeout=8)
        reads = []

        def load(scope):
            reads.append(scope.block)
            time.sleep(0.12)
            return fg.Quote(scope, 5, fg.clock(), current)

        group = fg.Group(market, load, by_revision=partition)

        def device(index):
            old = saved[index % 4]
            barrier.wait()
            generation, latest = group.fetch(old)
            full = fg.payload(latest, old, compact=False)
            body = fg.payload(latest, old)
            checked = fg.receive(market, body, old)
            fg.require(group.current(generation, checked) and checked.totals == current)
            # Each caller uses its own consent, watch and price cap.
            consent = index % 8 != 7
            cap = 99999 if index % 8 == 3 else 100000
            cost = checked.totals[index % 3]
            return len(body), len(full), consent and cost is not None and cost <= cap

        with ThreadPoolExecutor(max_workers=16) as pool:
            values = list(pool.map(device, range(16)))
        size, whole, ok = map(sum, zip(*values, strict=True))
        print(
            "기준판별 조회" if partition else "최신판 공동 조회",
            f"· 원본 {len(reads)}회 · 복원 {len(values)}대 · 알림 후보 {ok}건",
        )
        print(f"압축 본문 합계 {size}바이트 · 전체판만 보낼 때 {whole}바이트")

    trial(True)
    trial(False)
    print("이 기기에서만 진행한 모의 판정 · 주문과 실제 알림 0건")


if __name__ == "__main__":
    main()
