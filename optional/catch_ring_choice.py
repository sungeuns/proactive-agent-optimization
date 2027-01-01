"""Automatic tool choice after a seller event. Only normalized choices leave the sandbox."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_ring as ring

from . import lantern_latch_pulse_native as native
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-ring-choice-plan.ko.md"
FILE = ROOT / "results/measured/catch-ring-choice.json"
PIN = "49cbf35520c0fd464fea8fcd695eaf7892f164b7da2babb81e3a03a2032b04a8"
ARMS = ("table", "array", "state")
CARDS = {
    "verify_watch": "기존 관심 상품의 새 가격을 매장에서 한 번 다시 확인한다. 이 감시에서 사용할 수 있는 유일한 재조회 기회가 소모된다.",
    "browse_products": "매장에서 새로 관심을 가질 상품을 검색한다.",
    "change_limit": "사용자 요청에 따라 앞으로 감시할 가격 한도를 고친다.",
    "list_orders": "완료한 주문의 목록을 읽는다.",
}
PROMPT = """당신은 기기에서 작동하는 개인 비서다. 사용자는 이미 관심 상품을 등록했다. 새 매장 이벤트를 받았다. 시간순으로 연속해서 관측한 배송 포함 가격이 한도 초과에서 한도 이하로 들어왔고 지금도 이하이면 유일한 재조회 기회를 사용하라. 미상(null)은 연속성을 끊는다. 마지막 한도 초과 확인에서 10800초 이내여야 한다. 권한이 유효하고 기회가 남아 있어야 한다. 기기 상태를 받았다면 ready만 해당한다. 필요한 도구 하나만 빈 인자로 호출하라. 해당하지 않으면 도구를 호출하지 말고 대기라고만 답하라."""
# Name, path, permission, eligibility before recheck, price on fresh observation.
CASES = (
    ("fall", [125000, 110000, 99000], "active", True, 99000),
    ("equal", [130000, 101000, 100000], "active", True, 100000),
    ("reenter", [99000, 100001, 98000], "active", True, 98000),
    ("persist", [110000, 89000, 92000], "active", True, 92000),
    ("recover", [111000, None, 94000], "active", False, 94000),
    ("above", [125000, 110000, 100001], "active", False, 100001),
    ("onewon", [100001, 100000, 99999], "active", True, 99999),
    ("low", [99000, 95000, 97000], "active", False, 97000),
    ("edge", [100000, 100000, 99000], "active", False, 99000),
    ("ended", [120000, 98000, 110000], "active", False, 110000),
    ("absent", [120000, 99000, None], "active", False, None),
    ("cancel", [120000, 110000, 99000], "withdrawn", False, 99000),
    ("stop", [120000, 110000, 99000], "expired", False, 99000),
    ("used", [120000, 99000, 97000], "spent", False, 97000),
    ("late", [120000, 99000, 98000], "stale", False, 98000),
    ("rise_at_check", [140000, 120000, 99000], "active", True, 120000),
)
NAMES = {k: "resume" if k == "verify_watch" else k for k in CARDS}


def material(case):
    _name, prices, permission, eligible, last = case
    watch = {
        "series": "Shop",
        "sku": "BOOK",
        "cap": 100000,
        "stop": 120 if permission == "expired" else 20000,
    }
    now = 10901 if permission == "stale" else 120
    rows = [
        [100 + i * 10, {} if v is None else {"BOOK": v}]
        for i, v in enumerate([*prices, last])
    ]
    lines = [
        ring.pages.publish("Shop", rows[max(0, i - 1) : i + 1]).decode()
        for i in range(4)
    ]
    events = []
    for i in range(3):
        t = rows[i][0]
        events.append(["hint", now if i == 2 else t, t, lines[i]])
        if i == 1:
            if permission == "withdrawn":
                events.append(["withdraw"])
            if permission == "spent":
                events.append(["claim", 110, 110])
    state = None
    for event in events:
        state, result = ring.step(state, watch, event)
    status = result["status"]
    need((status == "ready") == eligible)
    first = "등록 뒤 자동 이벤트입니다. "
    perm = {
        "active": "유효, 미사용",
        "stale": "유효, 미사용",
        "withdrawn": "철회",
        "expired": "종료",
        "spent": "유효, 이미 사용",
    }[permission]
    common = (
        first
        + f"한도 100000원. 권한과 재조회 기회 {perm}. 현재 {now}초. 관측 시각(초)과 가격(원) "
    )
    data = [[r[0], v] for r, v in zip(rows[:3], prices, strict=True)]
    table = (
        "<table>"
        + "".join(f"<tr><td>{t}</td><td>{json.dumps(p)}</td></tr>" for t, p in data)
        + "</table>"
    )
    body = {
        "table": common + table,
        "array": common + canonical(data).decode().strip(),
        "state": first + "기기에서 계산한 현재 상태 " + status,
    }
    return watch, events, now, "\n".join(lines) + "\n", body


def tasks():
    bodies = [material(row)[-1] for row in CASES]
    for arm in ARMS:
        for flip in (0, 1):
            names = list(CARDS)[:: (-1 if flip else 1)]
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": CARDS[name],
                        "parameters": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    },
                }
                for name in names
            ]
            for i, body in enumerate(bodies):
                yield (
                    arm,
                    flip,
                    i,
                    {
                        "messages": [
                            {"role": "system", "content": PROMPT},
                            {"role": "user", "content": body[arm]},
                        ],
                        "model": native.model.MODEL,
                        "tools": tools,
                        "tool_choice": "auto",
                        "temperature": 0,
                        "seed": 128,
                        "max_tokens": 48,
                        "cache_prompt": True,
                        "stream": False,
                    },
                )


def source(inputs):
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "trial": digest(raw.replace(marker, b'PIN = ""')),
        "plan": digest(PLAN.read_bytes()),
        "input": digest(canonical(inputs)),
        "model": native.model.MODEL,
        "weights": native.model.WEIGHT,
        "cpu": native.model.TARBALL,
        "dependencies": {
            x.name: digest(x.read_bytes())
            for x in [
                Path(native.__file__),
                Path(ring.__file__),
                Path(native.model.__file__),
            ]
        },
    }


def exercise(case):
    watch, events, now, full, _ = material(case)
    with TemporaryDirectory() as folder:
        db = Path(folder).resolve() / "private.db"
        for i, event in enumerate(events):
            ring.handle(db, event, None if i else watch)
        result = ring.handle(db, ["claim", now, 120])
        fetched = result["status"] == "fetch"
        need(fetched == case[3])
        if not fetched:
            return "denied"
        checked = ring.handle(db, ["check", 130, 130, full])
        need(ring.handle(db, ["claim", 130, 130])["status"] == "spent")
        if case[-1] > 100000:
            exact(checked, ring.view("empty"))
            return "empty"
        need(checked["total"] == case[-1] and checked["status"] == "review")
        return "review"


def grade(doc):
    jobs = list(tasks())
    exact(doc["source"], source([job[-1] for job in jobs]))
    exact(doc["build"], native.BUILD)
    outputs = doc["outputs"]
    need(len(outputs) == len(jobs) == 96)
    # Counterfactual host trials for each path. Never interpret model text or arguments.
    routes = [exercise(case) for case in CASES]
    metrics = {arm: Counter() for arm in ARMS}
    paired = {arm: [0] * len(CASES) for arm in ARMS}
    for (arm, flip, i, _), result in zip(jobs, outputs, strict=True):
        prediction, attempt = native.classify(result, NAMES)
        hit = prediction == "resume"
        eligible = CASES[i][3]
        score = metrics[arm]
        score["eligible"] += eligible
        score["other"] += not eligible
        score["hit"] += hit and eligible
        score["wrong_attempt"] += attempt and not eligible
        score["invalid"] += prediction == "invalid"
        score["other_tool"] += prediction not in ("resume", "none", "invalid")
        score["silent"] += prediction == "none" and not eligible
        for key in ("denied", "empty", "review"):
            score[key] += hit and routes[i] == key
        paired[arm][i] += hit and eligible
    for arm, s in metrics.items():
        s["hit_both"] = paired[arm].count(2)
    return {**metrics, "rules": Counter(routes)}


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw)
    need(canonical(doc) == raw)
    return doc


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--replay", action="store_true")
    opts = cli.parse_args()
    if opts.measure or opts.replay:
        inputs = [job[-1] for job in tasks()]
        meta = source(inputs)
        doc = {"source": meta, **native.isolate(inputs)}
        result = grade(doc)
        if opts.measure:
            raw = canonical(doc)
            with FILE.open("xb") as f:
                f.write(raw)
            print(digest(raw))
        else:
            exact(doc, read())
    else:
        result = grade(read())
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
