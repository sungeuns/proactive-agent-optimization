"""Exercise two bundled local processes with fictional prices and disposable ledgers."""

import argparse
import json
import runpy
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLUS = ROOT / "OfferWatch-ReopenPlus.pyz"
REOPEN = PLUS if PLUS.is_file() else ROOT / "OfferWatch-Reopen.pyz"
SENTRY = ROOT / "OfferWatch-Sentry.pyz"
DELAY_MS = 950
KEY = ["PocketLab", "CL-101", "63122"]


def practice(host, receiver, publish, change, fee, cart_fee, waiter):
    app, w, need = host["app"], host["w"], host["need"]
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        first, csv, db = home / "first.csv", home / "region.csv", home / "private.db"
        now = w.now()
        rows = [
            [i, now - 4000 + 1000 * i, unit, 4000, True, now + 20000]
            for i, unit in enumerate((95000, 100000, 96000), 1)
        ]
        first.write_text(app.r.csv(KEY, rows[:1]), encoding="ascii")
        agent = receiver(REOPEN, db)
        need(agent.register(first, 100000, consent=True)["status"] == "watching")
        with agent:
            need(agent.request("read") == w.EMPTY)
            cutoff = w.now() + 300
            rows[-1][-1] = cutoff
            publish(csv, KEY, rows[-1])
            wait = agent.request("defer", docs=app.page(KEY, rows, "marked"))
            need(wait["status"] == "wait" and wait["at"] == cutoff)

        # Restart the private receiver. The seller sees only its own CSV.
        with agent, host["Source"](SENTRY, csv) as source:
            job = host["Listen"](db, source)
            time.sleep(max(0, cutoff - w.now()) / 1000)
            need(agent.request("due")["status"] == "due")
            if waiter:

                def post():
                    target = cutoff + DELAY_MS
                    while w.now() < target:
                        time.sleep(max(0, (target - w.now()) / 1000))
                    now = w.now()
                    publish(csv, KEY, [4, now, 96000, fee, True, now + 20000])
                    return w.now() - cutoff

                with ThreadPoolExecutor(max_workers=1) as pool:
                    pending = pool.submit(post)
                    decision = waiter(job)
                    posted = pending.result()
            else:
                need(job.poll() is None and job.last == rows[-1] and source.reads == 1)
                need(agent.request("read") == w.EMPTY)

                # Deliberately keep the expired row through the old 800 ms retry.
                # Listen.poll() consumes a change notification before reading again.
                posted = None
                stop = time.monotonic() + 6
                while time.monotonic() < stop:
                    now = w.now()
                    if posted is None and now >= cutoff + DELAY_MS:
                        need(source.reads == 1 and source.notifications == 0)
                        publish(csv, KEY, [4, now, 96000, fee, True, now + 20000])
                        posted = w.now() - cutoff
                    decision = job.poll()
                    if decision is not None:
                        break
                    time.sleep(0.015)
                else:
                    raise RuntimeError("새 판을 기다리는 시간이 지났습니다.")
            need(posted is not None and job.last[0] == 4)
            need(source.notifications == 1 and source.reads == 2)
            need(job.poll() is None and agent.request("read") == w.EMPTY)
            expected = "ask" if fee == 4000 else "skip"
            need(decision["status"] == expected)
            cart = "not_requested"
            if expected == "ask":
                need(decision["revision"] == 4 and agent.request("due") == decision)
                # Independent simulated quote, including a possible last-minute rise.
                stamp = w.now()
                response = agent.request(
                    "quote",
                    cart={
                        "ticket": decision["ticket"],
                        "scope": KEY,
                        "revision": 4,
                        "unit": 96000,
                        "fee": cart_fee,
                        "available": True,
                        "checked": stamp,
                        "until": stamp + 20000,
                    },
                )
                cart = response["status"]
                need(cart == ("ready" if cart_fee == 4000 else "skip"))
            inbox = agent.request("read")
            if cart == "ready":
                need(
                    inbox["status"] == "ready"
                    and inbox["total"] == 100000
                    and inbox["revision"] == 4
                    and inbox["until"] <= wait["until"]
                )
            else:
                need(inbox == w.EMPTY)
            need(agent.request("revoke")["status"] == "revoked")
            need(agent.request("read") == w.EMPTY)
            return {
                "case": change,
                "after_expiry_ms": posted,
                "public_total": 96000 + fee,
                "decision": decision["status"],
                "cart_total": None if cart == "not_requested" else 96000 + cart_fee,
                "cart": cart,
                "inbox": inbox["status"],
                "updates": source.notifications,
                "reads": source.reads,
                "revisions": [rows[-1][0], job.last[0]],
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="구조화된 실습 결과만 출력")
    parser.add_argument("--poll", action="store_true", help="비교용 15ms 방식 사용")
    args = parser.parse_args()
    helper = ROOT / "wait_changed.py"
    waiter = (
        runpy.run_path(str(helper))["wait_changed"]
        if not args.poll and helper.is_file()
        else None
    )
    # Both bundles use the same tools package. Extend its search path only
    # with the second trusted zipapp. Never import files from the working folder.
    sys.path.insert(0, str(SENTRY))
    import tools

    tools.__path__.append(str(REOPEN / "tools"))
    from tools.offerwatch_renew_runner_host import Receiver
    from tools.offerwatch_renew_sentry_app import publish

    host = runpy.run_path(str(ROOT / "offerwatch_renew_reopen_watch.py"))
    if not args.json:
        print(
            "한도 100,000원 · 3판 만료 후 4판을 기다립니다. 모의 카트만 사용합니다.",
            flush=True,
        )
    cases = []
    for name, label, fee, cart_fee in (
        ("same", "가격 유지", 4000, 4000),
        ("higher", "공개 배송비 1원 인상", 4001, None),
        ("cart_higher", "모의 카트에서만 1원 인상", 4000, 4001),
    ):
        row = practice(host, Receiver, publish, name, fee, cart_fee, waiter)
        cases.append(row)
        if not args.json:
            cart = "생략" if row["cart_total"] is None else f"{row['cart_total']:,}원"
            outcome = "표시 후보" if row["inbox"] == "ready" else "보류"
            print(
                f"{label} · 만료 {row['after_expiry_ms']}ms 뒤 갱신 · 공개 합계 {row['public_total']:,}원 · 카트 {cart} · {outcome}",
                flush=True,
            )
    if args.json:
        print(
            json.dumps({"cases": cases, "simulation": True, "alerts": 0, "orders": 0})
        )
    else:
        print(
            "각 실습에서 MCP 조회 2회, 갱신 통지 1회. 실제 표시나 주문 없이 임시 구독을 철회했습니다."
        )


if __name__ == "__main__":
    main()
