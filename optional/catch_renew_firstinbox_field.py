"""Replay a disposable Hermes CLI observation and test rediscovery with FirstInbox.

No Hermes installation, credentials, account or network needed for replay.
"""

import json
import re
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_renew_firstinbox as app

from . import catch_renew_firstinbox_field_capture as host
from . import catch_renew_firstinbox_field_link as link
from .catch_renew_firstinbox_field_link import (
    CAP,
    CASES,
    T,
    pinned,
    publish,
    reopen,
)

need = host.need
PIN = "37f9bbab6897cf2abedfe415ee820b22db9ddb51d197bbe5be629fd0cee69d73"
REPEAT = "cd82ccdfea3862826cfff2db9242b11431ce137de20cc4a897e8140e1d720ca6"
REPEAT_FILE = host.OUT.with_name("catch-renew-firstinbox-field-repeat.json")
OUT = host.ROOT / "results/catch-renew-firstinbox-field.json"


def exercise(data, case):
    need(case in CASES)
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        db = path / "private.db"
        item = {"id": 10, "sku": "OW-01", "cap": CAP, "enabled": True}
        watch = {"store": "trial", "items": [item]}
        need(not app.sync(publish(path, 0, 118000), watch, db, T * 1000))
        old = publish(path, 1, 105000)
        tick = (T + 1) * 1000
        (first,) = app.sync(old, watch, db, tick)
        prior = app.review(old, watch, db, link.cart(first, tick, 5000), tick)
        need(prior["action"] == "replace" and prior["total"] == CAP)
        # No visibility receipt arrived. Re-open this private SQLite file,
        # using actual Hermes command output as the lookup for the old card.
        item["enabled"] = case != "withdrawn"
        folder = publish(
            path, 2, 104000 if case == "lower_price" else 105000, case != "sold_out"
        )
        index = {"unpin": data["removed"], "different_thread": data["misbound"]}.get(
            case, data["busy"]["index"]
        )
        second = data["removed"] if case == "unpin_during_review" else index
        return reopen(folder, watch, db, prior, case, index, lambda: second)


def reviews(data):
    result = {case: exercise(data, case) for case in CASES}
    for case, outcome in result.items():
        need(outcome.get("total") == CASES[case])
    return result


def by_id(rows, ids):
    table = {r["id"]: r for r in rows}
    need(len(rows) == len(table) and set(table) == ids)
    return table


def check_export(rows, n):
    table = by_id(rows, {host.CLI, host.MSG, host.CRON, host.RAW})
    titles = {
        host.CLI: host.MARK if n else host.IDLE,
        host.MSG: "본문 기록",
        host.RAW: "금액 기록",
        host.CRON: None,
    }
    counts = {}
    for sid, row in table.items():
        need(row["title"] == titles[sid])
        msgs = row["messages"]
        if sid == host.CRON:
            need(row["source"] == "cron")
        else:
            need(row["source"] == "cli" and msgs[0][:2] == ["user", host.USER])
            msgs = msgs[1:]
        need(len(msgs) == (0 if sid == host.CLI else n))
        for role, content, uid in msgs:
            need(
                role == "assistant"
                and content == (host.PRICE if sid == host.RAW else host.MARK)
            )
            if sid != host.CRON:
                need(uid == ("a17" if sid == host.RAW else "event-a17"))
        counts[sid] = len(msgs) + int(row["title"] == host.MARK)
    return counts


def check_index(index, n, removed=False, misbound=False):
    ids = {host.MSG, host.RAW}
    if not removed:
        ids.add(host.CLI)
    rows = by_id(app.pages.content(index.encode()), ids)
    need(pinned(index) == (not removed))
    for sid, row in rows.items():
        need(row["source"] == "cli")
        need(
            type(row["message_count"]) is int
            and row["message_count"] == (1 if sid == host.CLI else n + 1)
        )
    need(rows[host.MSG]["title"] == (host.MARK if misbound else "본문 기록"))
    need(rows[host.RAW]["title"] == "금액 기록")
    return rows


def visible(page, busy):
    result = {}
    noise = {f"ow-other-{i:02}" for i in range(24)} if busy else set()
    ordinary = {host.CLI, host.MSG, host.RAW}
    for command in ("default", "all", "pinned"):
        lines = [line for line in page[command].splitlines() if " ow-" in line]
        ids = {line.split()[-1] for line in lines}
        need(len(ids) == len(lines))
        if busy and command == "default":
            need(len(ids) == 20 and ids <= noise)
        elif command == "all":
            need(ids == ordinary | noise | {host.CRON})
        else:
            need(ids == ordinary)
        need("110000" not in page[command])
        marks = [line.split()[-1] for line in lines if host.MARK in line]
        need(marks == ([host.CLI] if host.CLI in ids else []))
        result[command] = {
            "rows": len(lines),
            "cron": host.CRON in ids,
            "marker": len(marks),
        }
    return result


def summarize(record):
    need(record["hermes_commit"] == host.COMMIT and record["sources"] == host.sources())
    data = record["trial"]
    need(type(data["retries"]) is int and data["retries"] == 11)
    n = data["retries"] + 1
    need(
        all(
            f"Pinned session '{sid}'" in data["pin"]
            for sid in (host.CLI, host.RAW, host.MSG)
        )
    )
    need(f"Unpinned session '{host.CLI}'" in data["unpin"])
    need(host.IDLE in data["reset"] and host.MARK in data["rename"])
    copies = {
        k: check_export(data[k], expected)
        for k, expected in (("before", 0), ("after", 1), ("export", n))
    }
    first = check_index(data["restart_index"], 1)
    for key in ("small", "busy"):
        rows = check_index(data[key]["index"], n)
        need(rows[host.CLI] == first[host.CLI])
    check_index(data["removed"], n, removed=True)
    check_index(data["misbound"], n, removed=True, misbound=True)
    listings = {k: visible(data[k], k == "busy") for k in ("small", "busy")}
    scenarios = reviews(data)
    need(data["fresh"] == scenarios["lower_price"])
    need(
        data["confirmed"]["stale_rejected"] is True
        and data["confirmed"]["receipt"] == "recorded"
    )
    need(data["confirmed"]["reopen"] == {"decision": "no_job"})
    return {
        "hermes_commit": host.COMMIT,
        "scope": "disposable local sessions, synthetic cart, stdout and simulated receipt",
        "retries": data["retries"],
        "title_or_message_copies": copies,
        "cli": listings,
        "connected": {"output": data["fresh"], **data["confirmed"]},
        "separate_replays": scenarios,
    }


def read_raw(path=host.OUT, expected=PIN):
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == expected)
    return app.pages.content(raw)


def compare(a, b):
    left = summarize(a)
    right = summarize(b)
    need(left == right)

    # Generated first-message IDs distinguish sessions in fresh profiles.
    def first_message(raw):
        return next(
            r["messages"][0][2] for r in raw["trial"]["before"] if r["id"] == host.CLI
        )

    need(first_message(a) != first_message(b))
    return left


def replay():
    result = compare(read_raw(), read_raw(REPEAT_FILE, REPEAT))
    return {"sha256": PIN, "repeat_sha256": REPEAT, "profiles": 2, **result}


def frozen():
    result = replay()

    def encode(obj):
        return json.dumps(obj, sort_keys=True, allow_nan=False)

    need(encode(app.pages.content(OUT.read_bytes())) == encode(result))
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["--demo"]:
        cases = frozen()["separate_replays"]
        print("Hermes 고정 목록에서 찾은 제목")
        print(host.MARK)
        print("별도 시험 프로그램의 장바구니 재검토")
        for k, label in [
            ("same", "이전과 동일"),
            ("lower_price", "상품가 인하"),
            ("lower_fee", "수수료 면제"),
            ("one_over", "한도 1원 초과"),
            ("expired", "행사 종료"),
            ("unpin", "고정 해제"),
        ]:
            now = cases[k]
            print(label, f"{now['total']:,}원" if "total" in now else "표시 보류")
    elif len(sys.argv) == 3 and sys.argv[1] == "--compare":
        name = sys.argv[2]
        need(re.fullmatch(r"[a-f0-9]{64}\.json", name))
        path = host.WORK / name
        need(path.is_file() and not path.is_symlink())
        compare(read_raw(), read_raw(path, path.stem))
        print("새 프로필의 목록·중복·복구 결과가 첫 관측과 일치합니다.")
    else:
        need(not sys.argv[1:])
        print(json.dumps(frozen(), ensure_ascii=False, indent=2))
