"""Replay an exported, synthetic Blend scenario. No URL, credential or permission inputs."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern import blend as demo
from tools import lantern_blend as agent
from tools.lantern_bulletin import unique
from tools.lantern_cart import integer, need

MAX_BYTES = 2048


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    need(
        type(data) is dict
        and data.keys() == {"type", "order", "budget", "event", "before", "after"}
    )
    need(
        data["type"] == "offerwatch.blend.demo/1"
        and data["event"] in ("first", "better")
    )
    order = data["order"]
    need(type(order) is list and 2 <= len(order) <= 20)
    need(
        all(integer(i) and i in demo.IDS for i in order)
        and len(set(order)) == len(order)
    )
    need(integer(data["budget"]) and 1 <= data["budget"] <= 999999999)
    for period in ("before", "after"):
        item = data[period]
        need(type(item) is dict and item.keys() == {"count", "limit"})
        need(integer(item["count"]) and 1 <= item["count"] <= 20)
        need(integer(item["limit"]) and item["limit"] in (0, 2))
    return data


def _run(data, mode):
    # Only this disposable, synthetic storefront is available to the demo.
    grant = demo.grant(
        mode, data["event"], order=tuple(data["order"]), ceiling=data["budget"]
    )
    now = demo.NOW
    rules = data["before"]
    reads = quotes = 0

    def fetch(path):
        nonlocal reads
        need(path == demo.PAGE.path())
        reads += 1
        terms = demo.terms(mode, rules["limit"], members=demo.IDS[: rules["count"]])
        return demo.page(mode, terms)

    def quote(lines, code):
        nonlocal quotes
        need(quotes == 0 and all(i <= 50 + rules["count"] for i, _, _ in lines))
        quotes += 1
        return demo.quote(lines, code, rules["limit"])

    cfg = {"clock": lambda: now, "permitted": lambda x: x == grant, "fetch": fetch}
    with TemporaryDirectory(prefix="blend-demo-") as folder:
        state = Path(folder) / "demo.db"

        def wake():
            with closing(sqlite3.connect(state)) as db:
                return agent.wake(db, grant, read_cart=quote, **cfg)

        with closing(sqlite3.connect(state)) as db:
            agent.enroll(db, grant, **cfg)
        now += 1000
        need(wake() == ("unchanged", None) and reads == 2 and quotes == 0)
        rules = data["after"]
        now += 1000
        status, item = wake()
        counters = reads, quotes
        now += 1000
        terminal = "spent" if item else "closed"
        need(wake() == (terminal, None) and counters == (reads, quotes))
    need(status in ("ready", "unchanged", "over_budget"))
    # Do not return a synthetic coupon, a timestamp or an executable action.
    return {
        "status": status,
        "basket": {k: item[k] for k in ("sku", "krw", "without")} if item else None,
        "reads": reads,
        "carts": quotes,
        "repeat": terminal,
    }


def replay(raw):
    data = parse(raw)
    results = {k: _run(data, k) for k in ("scope", "html", "json")}
    need(results["html"] == results["json"])
    return {
        "simulation": True,
        "networkRequests": 0,
        "deliveries": 0,
        "orders": 0,
        "results": results,
    }


def main():
    try:
        need(len(sys.argv) == 1)
        result = replay(sys.stdin.buffer.read(MAX_BYTES + 1))
    except (ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
        raise SystemExit("유효한 한국어 조합 실습 파일 한 개만 사용하세요.") from None
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
