"""Offline example in the extracted Runner kit. Local ephemeral data only."""

import argparse
import runpy
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zone", choices=("63122", "04524"), default="63122")
    parser.add_argument(
        "--mode",
        choices=("html", "offers", "early", "late", "both", "text", "marked", "csv"),
        default="csv",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    exe = root / "OfferWatch-Runner.pyz"
    sys.path.insert(0, str(exe))
    from tools import offerwatch_renew_runner as agent

    receiver = runpy.run_path(str(root / "offerwatch_renew_runner_host.py"))["Receiver"]
    key, rows = agent.w.parse((root / (args.zone + ".csv")).read_text(encoding="ascii"))
    shift = time.time_ns() // 1000000 - rows[-1][1] - 100
    fresh = [[r, t + shift, u, f, ok, end + shift] for r, t, u, f, ok, end in rows]
    docs = agent.document(key, fresh, args.mode)
    # The user is independent of the two regions and the host never opens a socket.
    print("모의 실습 · 임시 장부와 모의 카트 · 실제 알림과 주문 없음")
    print("조회", len(docs), "회 · 기기 한도 100,000원 ·", args.zone)
    with tempfile.TemporaryDirectory() as home:
        folder = Path(home).resolve()
        host = receiver(exe, folder / "private.db")
        src = folder / "first.csv"
        src.write_text(agent.csv(key, fresh[:1]), encoding="ascii")
        print("등록", host.register(src, 100000, consent=True)["status"])
        with host:
            req = host.request("visit", docs=docs)
            print("판정", req["status"])
        with host:
            again = host.request("visit", docs=docs)
            if req != again:
                raise RuntimeError("재시작 후 판정이 달라졌습니다.")
            if req["status"] == "ask":
                rev, _, unit, fee, available, end = fresh[-1]
                # Reusing the last sample is only for a simulation. A host must
                # ask the independent checkout provider just before showing.
                reply = {
                    "ticket": req["ticket"],
                    "scope": key,
                    "revision": rev,
                    "checked": time.time_ns() // 1000000,
                    "unit": unit,
                    "fee": fee,
                    "available": available,
                    "until": end,
                }
                msg = host.request("quote", cart=reply)
                print("재시작 후 모의 카트", msg["status"], str(msg["total"]) + "원")
                h = host.request("claim", ttl=5000)
                if host.request("check", handle=h)["status"] != "live":
                    raise RuntimeError("표시권이 만료됐습니다.")
                print("표시 전 반납", host.request("release", handle=h)["status"])
            else:
                print("재시작 후 카트 확인 없음", host.request("read")["status"])
            print("구독 철회", host.request("revoke")["status"])
            print("철회 후", host.request("read")["status"])


if __name__ == "__main__":
    main()
