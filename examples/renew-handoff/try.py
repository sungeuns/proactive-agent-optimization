"""Run a disposable offline handoff with two fresh Python processes."""

import multiprocessing
import os
import runpy
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE / "relay.py").is_file() or (HERE / "merge.py").is_file():
    RELAY, MERGE = HERE / "relay.py", HERE / "merge.py"
else:
    TOOLS = HERE.parent.parent / "tools"
    RELAY = TOOLS / "offerwatch_renew_handoff_relay.py"
    MERGE = TOOLS / "offerwatch_renew_postmark_merge.py"


def receive(db):
    append = runpy.run_path(str(RELAY))["append"]
    notice = {
        "arm": "queue",
        "prior": [1, 1200, 105000, 1],
        "record": [2, 3000, 100000, 1],
        "received": 3150,
        "end": 7000,
        "sale_to": 7000,
        "http": 204,
        "size": 2300,
    }
    if not append(db, notice):
        raise RuntimeError("첫 공지를 저장하지 못했습니다.")
    os._exit(43)  # Stop immediately after commit, before forwarding anything.


def recover(db):
    relay = runpy.run_path(str(RELAY))
    stream = runpy.run_path(str(MERGE))["Stream"]

    def read():
        notice = relay["latest"](db, ("queue",))
        if notice is None:
            raise RuntimeError("저장된 공지를 찾지 못했습니다.")
        return notice

    def observe(agent, notice, at):
        return agent.observe(
            http=notice["http"],
            at=at,
            current=notice["record"],
            prior=notice["prior"],
            end=notice["end"],
        )

    agent = stream()
    saved = read()
    if observe(agent, saved, 4550) != "new":
        raise RuntimeError("복구한 공지를 처리하지 못했습니다.")
    seq, _, total, _ = saved["record"]
    print(
        f"2. 재시작 후 순번 {seq} 복구 · 배송 포함 {total:,}원 · 마감까지 {saved['end'] - 4550:,}ms"
    )

    retry = saved | {"received": 4600, "size": 2310}
    if relay["append"](db, retry) or read() != saved:
        raise RuntimeError("재전송으로 최초 저장 기록이 바뀌었습니다.")
    if observe(agent, retry, 4600) != "duplicate":
        raise RuntimeError("같은 공지를 두 번 처리했습니다.")
    print("3. 중복 제거 · 같은 공지를 다시 받아도 알림 후보는 총 1건")

    # An agent that first reads at the deadline cannot rely on prior deduplication.
    late = read()
    if observe(stream(), late, late["end"]) != "expired":
        raise RuntimeError("마감 시각에 공지를 차단하지 못했습니다.")
    print("4. 만료 차단 · 마감 시각에 처음 읽은 에이전트의 알림 후보는 0건")


def run_worker(target, db, expected):
    worker = multiprocessing.get_context("spawn").Process(target=target, args=(db,))
    worker.start()
    worker.join(10)
    if worker.is_alive():
        worker.kill()
        worker.join()
        raise RuntimeError("실험 제한 시간을 넘겼습니다.")
    if worker.exitcode != expected:
        raise RuntimeError("실험이 예상과 다르게 종료됐습니다.")


def main():
    if len(sys.argv) != 1:
        raise SystemExit("실행 방법  python3 -I -B -S try.py")
    if not RELAY.is_file() or not MERGE.is_file():
        raise SystemExit("실험 파일을 찾을 수 없습니다. ZIP 전체를 함께 풀어 주세요.")
    print("RP-01 할인 공지 실험 · 모의 시각 사용 · 실제 발송 없음", flush=True)
    with tempfile.TemporaryDirectory() as home:
        db = Path(home).resolve() / "relay.sqlite"
        run_worker(receive, db, 43)
        print("1. SQLite 저장 직후 수신기 종료 · 에이전트 전달 전", flush=True)
        run_worker(recover, db, 0)
    print("검증 완료 · 임시 저장소 삭제")


if __name__ == "__main__":
    main()
