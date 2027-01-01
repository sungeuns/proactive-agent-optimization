"""Exploratory local routing after inspecting the first automatic choices."""

import argparse
import json
from collections import Counter
from pathlib import Path

from . import catch_ring_choice as c
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-ring-dispatch.json"
PLAN = ROOT / "research/catch-ring-dispatch-plan.ko.md"
PIN = "111ebc7bb3ab512773d70b21c41097ca4ef7466ca17b7c50893efb32ff761d3f"
MESSAGES = {
    "ready": "배송 포함 가격이 한도를 초과했다가 예산 안으로 다시 들어왔습니다. 유효한 감시의 유일한 재조회 기회가 남아 있습니다.",
    "waiting": "현재 가격이 새로 예산 범위에 들어왔다는 증거가 없습니다. 재조회할 조건이 충족되지 않았습니다.",
    "spent": "이미 유일한 재조회 기회를 사용했습니다.",
    "withdrawn": "사용자가 감시를 철회했고 재조회 권한이 없습니다.",
    "expired": "감시 기간이 끝났고 재조회 권한이 없습니다.",
}


def inputs():
    cases = []
    unique = []
    for base, flip, i, payload in c.tasks():
        if base != "state":
            continue
        msg = payload["messages"][1]
        status = msg["content"].split()[-1]
        text = msg | {
            "content": "등록 뒤 기기에서 판정한 이벤트입니다. " + MESSAGES[status]
        }
        for arm in ("sentence", "pause"):
            tools = payload["tools"].copy()
            if arm == "pause":
                pause = {
                    "type": "function",
                    "function": {
                        "name": "stay_idle",
                        "description": "새 재조회 조건을 충족하지 않으면 사용한다. 어떤 조치도 하지 않고 기다린다.",
                        "parameters": tools[0]["function"]["parameters"],
                    },
                }
                tools.insert(0 if flip else len(tools), pause)
            req = payload | {"tools": tools, "messages": [payload["messages"][0], text]}
            if req not in unique:
                unique.append(req)
            cases.append((arm, flip, i, unique.index(req)))
    return unique, cases


def sources(requests):
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": digest(PLAN.read_bytes()),
        "code": digest(code.replace(marker, b'PIN = ""')),
        "first": c.PIN,
        "requests": digest(canonical(requests)),
        "model": c.native.model.MODEL,
    }


def grade(doc):
    requests, jobs = inputs()
    exact(doc["source"], sources(requests))
    exact(doc["build"], c.native.BUILD)
    need(len(doc["outputs"]) == len(requests) == 20)
    rows = {k: Counter() for k in ("sentence", "pause", "guarded_sentence", "rules")}
    routes = [c.exercise(case) for case in c.CASES]
    for arm, _flip, i, n in jobs:
        got, attempt = c.native.classify(
            doc["outputs"][n],
            c.NAMES | ({"stay_idle": "pause"} if arm == "pause" else {}),
        )
        eligible = c.CASES[i][3]
        for key in [arm, "guarded_sentence", "rules"] if arm == "sentence" else [arm]:
            rule = key == "rules"
            called = not rule and (key != "guarded_sentence" or eligible)
            hit = eligible if rule else called and got == "resume"
            row = rows[key]
            row["invocations_if_uncached"] += called
            row["hits"] += hit and eligible
            row["reviews"] += hit and routes[i] == "review"
            row["wrong_attempt"] += called and attempt and not eligible
            row["other"] += called and got not in ("resume", "pause", "none")
            row["idle_call"] += called and got == "pause"
            row["invalid"] += called and got == "invalid"
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    c.read()
    if args.measure or args.replay:
        req, _ = inputs()
        data = {"source": sources(req), **c.native.isolate(req)}
        grade(data)
        if args.measure:
            with FILE.open("xb") as f:
                f.write(canonical(data))
            print(digest(canonical(data)))
        else:
            exact(data, json.loads(FILE.read_bytes()))
    else:
        raw = FILE.read_bytes()
        need(digest(raw) == PIN)
        data = json.loads(raw)
        need(canonical(data) == raw)
    print(json.dumps(grade(data)))


if __name__ == "__main__":
    main()
