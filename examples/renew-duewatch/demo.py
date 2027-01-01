"""A 2-second local timer and simulated display. No user files or desktop access."""

import json
import runpy
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace


def main():
    folder = Path(__file__).resolve().parent
    lease = SimpleNamespace(**runpy.run_path(str(folder / "lease.py")))
    wake = lease.wake
    agent = lease.agent
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "w.json"
        start = agent.clock()

        def stamp():
            return agent.clock() - start

        def line(text):
            print(f"{stamp():>5}ms   {text}", flush=True)

        def row(name, delay):
            return {
                "sku": name,
                "state": "active",
                "receivedAt": start,
                "cost": 600,
                "until": start + 5000,
                "hint": {"reviewAt": start + delay},
            }

        a, b, c = row("A", 350), row("B", 1400), row("C", 1550)

        def publish():
            temp = path.with_suffix(".new")
            temp.write_text(
                json.dumps({"format": agent.FORMAT, "watches": [a, b, c]}),
                encoding="utf-8",
            )
            temp.replace(path)

        publish()
        line("예약  A 350ms · B 1,400ms · C 1,550ms")

        def edit():
            time.sleep(0.72)
            b["hint"]["reviewAt"] = agent.clock()
            c["state"] = "revoked"
            line("B가 일찍 풀렸습니다. C는 관심을 철회했습니다.")
            publish()

        worker = threading.Thread(target=edit)
        worker.start()
        seen = []

        def receive(value):
            current = agent.read_resource(path)
            for item in value["items"]:
                if item in current["items"]:
                    seen.append(item["sku"])
                    line(item["sku"] + " 확인 요청 · 장바구니 검산 필요")

        try:
            stats = wake.run(path, limit=1750, guard=30000, emit=receive)
        finally:
            worker.join()
        line(f"확인 목록 {seen} · 정기 확인 {stats['guard']}회")
        token = lease.ticket(path, "B")

        def show(ms):
            line(f"가상 화면 표시 시작 · 최대 {ms}ms")
            return "B"

        def rehold():
            b["hint"]["reviewAt"] = None
            publish()

        change = threading.Timer(0.16, rehold)
        change.start()
        try:
            why = lease.display(
                path, token, show, lambda sku: line(sku + " 가상 화면 닫기")
            )
        finally:
            change.join()
        if seen != ["A", "B"] or why != "changed":
            raise RuntimeError("기기 시계와 부하를 확인한 뒤 다시 실행하세요.")
        line("예약과 변경 확인 완료 · 실제 장바구니, 알림, 주문 없음")


if __name__ == "__main__":
    main()
