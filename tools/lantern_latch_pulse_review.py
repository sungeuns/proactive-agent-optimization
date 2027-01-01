"""Local experiment. Run once from a trusted Linux terminal, outside model discovery."""

import argparse
import os
import select
import sys
import termios

from tools import lantern_latch_pulse_assistant as server
from tools import lantern_latch_pulse_confirm as confirm

LABELS = {
    "ko": (
        "기존 알림 전체에서 검산할 후보가 있는지만 확인합니다. 상품별 내역이나 과거 알림은 표시하지 않습니다.",
        "30초 안에 Y와 Enter를 누르면 한 번만 조회합니다. Enter만 누르면 취소합니다.",
        "검산할 새 할인이 있습니다. 구매 전 가격과 재고를 다시 확인하세요.",
        "현재 남아 있는 검산 후보가 없습니다. 이미 종료된 할인은 알 수 없습니다.",
        "판단할 수 없습니다. 가격표와 감시 상태를 확인하세요.",
    ),
    "en": (
        "Check for any pending match across saved alerts. No item list or past notifications.",
        "Type Y and Enter within 30 seconds to check once. Press Enter alone to cancel.",
        "A discount needs verification. Check the price and stock before buying.",
        "No pending match now. This excludes deals that have already ended.",
        "Uncertain. Check the price feed and watch state.",
    ),
    "ja": (
        "保存した通知全体で再確認の候補があるかだけを調べます。商品一覧や過去の通知は表示しません。",
        "30秒以内に Y と Enter で今回だけ確認します。Enter だけでキャンセルします。",
        "確認が必要な値下げがあります。購入前に価格と在庫を再確認してください。",
        "現在の候補はありません。すでに終了した値下げはわかりません。",
        "判定できません。価格データと監視状態を確認してください。",
    ),
}


RESULT = {
    "ko": (
        "결과는 이 터미널에만 표시됩니다.",
        "조회가 취소됐습니다.",
        "승인 시간이 지났습니다.",
        "조회할 수 없습니다. 파일과 감시 상태를 확인하세요.",
    ),
    "en": (
        "The result stays in this terminal.",
        "Check cancelled.",
        "Approval timed out.",
        "Check unavailable. Verify your files and watch state.",
    ),
    "ja": (
        "結果はこの端末だけに表示されます。",
        "確認をキャンセルしました。",
        "承認の時間切れです。",
        "確認できません。ファイルと監視状態を確認してください。",
    ),
}


def review(reader, lang, sample, ask):
    """Use the exact in-process form protocol of the packaged 0.2.0 adapter."""
    gate = confirm.Gate(reader, lang, sample=sample)
    params = {
        "name": server.TITLE,
        "arguments": {},
        "_meta": {
            server.KEY + "protocolVersion": server.MODERN,
            server.KEY + "clientCapabilities": {"elicitation": {"form": {}}},
            server.KEY + "clientInfo": {"name": "local-terminal", "version": "1"},
        },
    }

    def call(number, **extra):
        (reply,) = gate.handle(
            {
                "jsonrpc": "2.0",
                "id": number,
                "method": "tools/call",
                "params": params | extra,
            }
        )
        if reply.get("id") != number or "result" not in reply:
            raise ValueError
        return reply["result"]

    initial = call(1)
    form = {"method": "elicitation/create", "params": confirm.form(lang, sample)}
    if initial.get("resultType") != "input_required" or initial.get(
        "inputRequests"
    ) != {"confirm": form}:
        raise ValueError
    granted = ask(form["params"]["message"], lang) is True
    decision = (
        {"action": "accept", "content": {"review": True}}
        if granted
        else {"action": "decline"}
    )
    result = call(
        2, requestState=initial["requestState"], inputResponses={"confirm": decision}
    )
    if not granted:
        return "cancelled"
    if result.get("isError") is not False or result.get("resultType") != "complete":
        return None
    for status in ("needs_verification", "no_match", "uncertain"):
        if result.get("structuredContent") == server.reply(status, sample):
            return status
    raise ValueError


def prompt(message, lang):
    fd = sys.stdin.fileno()
    if not termios.tcgetattr(fd)[3] & termios.ICANON:
        return False
    termios.tcflush(fd, termios.TCIFLUSH)
    print(message, LABELS[lang][1], "> ", sep="\n", end="", flush=True)
    try:
        if not select.select([fd], [], [], confirm.WAIT)[0]:
            print()
            raise TimeoutError
        # Reject extra queued lines, e.g. a multiline paste. Terminal control
        # still belongs to the owner, who can automate a pseudo-terminal.
        return (
            os.read(fd, 8) in (b"Y\n", b"y\n")
            and not select.select([fd], [], [], 0.04)[0]
        )
    finally:
        termios.tcflush(fd, termios.TCIFLUSH)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--lang", choices=LABELS, default="ko")
    for key in ("source", "device", "series"):
        parser.add_argument("--" + key)
    opts = parser.parse_args()
    paths = opts.source, opts.device, opts.series
    sample = all(p is None for p in paths)
    if not sample and not all(paths):
        parser.error("Supply --source, --device and --series together")
    if (
        not sys.stdin.isatty()
        or not sys.stdout.isatty()
        or os.fstat(0).st_rdev != os.fstat(1).st_rdev
    ):
        parser.error("Use a single interactive terminal")
    labels = LABELS[opts.lang]
    local, cancelled, timeout, unavailable = RESULT[opts.lang]
    scope = confirm.COPY[opts.lang][0 if sample else 1]
    print(scope, "·", labels[0], local)
    try:
        reader = server.Sample() if sample else server.Reader(*paths)
        status = review(reader, opts.lang, sample, prompt)
    except TimeoutError:
        status = "timeout"
    except KeyboardInterrupt:
        status = "cancelled"
    except (OSError, ValueError, termios.error):
        status = None
    messages = {
        "needs_verification": labels[2],
        "no_match": labels[3],
        "uncertain": labels[4],
    }
    text = messages.get(
        status, {"cancelled": cancelled, "timeout": timeout}.get(status, unavailable)
    )
    print(scope, "·", text)
    return 0 if status in messages else 1


if __name__ == "__main__":
    sys.exit(main())
