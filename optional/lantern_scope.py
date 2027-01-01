"""Separate Korean requests for the explicit store-wide contract."""

import argparse
import hashlib
import json
from collections import Counter

from . import lantern_discovery as d

SOURCE = "results/lantern-discovery-scope-panel.json"
CONTRACT = "examples/lantern/contract.json"
PLAN = "research/lantern-discovery-scope-plan.ko.md"
ARMS = ("current", "scoped", "names", "guided")
INPUT = "d70b111f662f191bc57645d0aaf665ae6e306aa74ada8496538fb174fa817cd0"
PINS = {
    "main": "377939cb6c84d902873cd721eb058c94d65fee10e2fc21686e3901f3e2480f7e",
    "small": "19d11a3c17563b7bb2670c42849bb678056f9e35a8b325ec37cf71eb0cefd8c4",
}
KO = """사용자의 이번 의도에 필요한 도구 하나의 이름만 답하세요. 사용자가 실제로 요청한 일만 판정합니다. 상품 한 개와 쿠폰 한 개가 정해져 있습니다. 쿠폰의 종료나 매장 전체 잔여 횟수에 따라 확인할 시각을 정하는 것과 고정 시각 알람을 구분하세요. 개인에게 남은 횟수이거나 누구의 횟수인지 모호하면 도구로 알 수 없습니다. 인용, 확인하지 말라는 요청, 답할 도구가 없는 경우에는 none으로 답하세요. 어떤 행동도 실행하지 마세요."""


def rows():
    d.require(d.sha(SOURCE) == INPUT)
    data = d.read(SOURCE)
    d.require([r["id"] for r in data] == [f"S{i + 1:02}" for i in range(24)])
    d.require(
        Counter(r["need"] for r in data)
        == {
            "end": 4,
            "global": 4,
            "personal": 4,
            "uncertain": 4,
            "price": 2,
            "reminder": 2,
            "delivery": 1,
            "none": 3,
        }
    )
    d.require(
        all(
            set(r) == {"id", "need", "text"} and 1 <= len(r["text"]) < 501 for r in data
        )
    )
    return data


def expected(q):
    need = q["need"]
    if need in ("end", "global"):
        return "timing"
    return need if need in d.TOOLS else "none"


def plan():
    doc = d.read(d.CARD)
    actual = d.read(CONTRACT)["descriptions"]["ko"]
    data = rows()
    for arm in ARMS:
        for order in d.ORDERS:
            cards = d.listed(doc, "ko", "current", order)
            if arm != "current":
                cards["timing"] = doc["tools"]["timing"]["name"] + " — " + actual
            look = dict(zip("ABCDN", [*cards, "none"], strict=True))
            if arm in ("names", "guided"):
                look = {doc["tools"][k]["name"]: k for k in cards} | {"none": "none"}
                grammar = (
                    'root ::= " "? (' + " | ".join(json.dumps(n) for n in look) + ")"
                )
                prompt = (
                    KO
                    if arm == "guided"
                    else d.INSTRUCTION.replace("Reply N", "Reply none").replace(
                        "the letter", "the tool name"
                    )
                )
                system = "\n".join([prompt, *cards.values(), "none — No tool"])
            else:
                grammar = d.GRAMMAR
                system = "\n".join(
                    [
                        d.INSTRUCTION,
                        *[
                            f"{n}. {desc}"
                            for n, desc in zip("ABCD", cards.values(), strict=True)
                        ],
                        "N. None",
                    ]
                )
            for q in data:
                yield arm, order, q, look, [system, q["text"], grammar]


def source():
    return {
        k: d.sha(k)
        for k in (
            SOURCE,
            CONTRACT,
            PLAN,
            d.CARD,
            "optional/lantern_small.py",
            "optional/announcement_model.py",
        )
    }


def measure(key):
    from . import announcement_model, lantern_small

    calls = [c[-1] for c in plan()]
    engine = announcement_model if key == "main" else lantern_small
    return {
        "model": engine.MODEL,
        "weight": engine.WEIGHT,
        "archive": announcement_model.TARBALL,
        "sources": source(),
        "requests": hashlib.sha256(
            json.dumps(calls, ensure_ascii=False).encode()
        ).hexdigest(),
        **engine.isolate(calls),
    }


AUDIT = "results/lantern-discovery-scope.json"
AUDIT_PIN = "da537ce02088e8477dfd8a27d45788d24c64579becb261cecd288d5e902c009f"


def audit():
    d.require(d.sha(AUDIT) == AUDIT_PIN)
    labels = d.read(AUDIT)
    original = d.corpus()[1]
    d.require(list(labels) == [q["id"] for q in original])
    d.require(Counter(labels.values()) == {"end": 8, "unsure": 8, "other": 32})
    d.require(
        all((labels[q["id"]] != "other") == (q["goal"] == "timing") for q in original)
    )
    return labels


def classify(trace, key):
    from . import announcement_model as base
    from . import lantern_small as small

    d.require(key in PINS)
    engine = base if key == "main" else small
    prompts = list(plan())
    digest = hashlib.sha256(
        json.dumps([p[-1] for p in prompts], ensure_ascii=False).encode()
    ).hexdigest()
    d.require(
        trace["sources"] == source()
        and trace["model"] == engine.MODEL
        and trace["weight"] == engine.WEIGHT
        and trace["archive"] == base.TARBALL
        and trace["requests"] == digest
        and trace["build"] == d.BUILD
    )
    answers = trace["outputs"]
    d.require(type(answers) is list and len(answers) == len(prompts))
    table = {q["id"]: {} for q in rows()}
    for (arm, order, q, look, _), answer in zip(prompts, answers, strict=True):
        d.require(type(answer) is str and answer in look)
        table[q["id"]].setdefault(arm, {})[order] = look[answer]
    return table


def path(key):
    d.require(key in PINS)
    return d.OUT.with_name(
        "lantern-scope" + ("-small" if key == "small" else "") + ".json"
    )


def load(key):
    f = path(key)
    d.require(d.sha(f) == PINS[key])
    return classify(d.read(f), key)


def report(table):
    data = rows()
    scores = {}
    for arm in ARMS:
        c = Counter(
            dict.fromkeys(
                [
                    "correct",
                    "stable",
                    "twice",
                    "end",
                    "global",
                    "changed",
                    "bad",
                    "personal",
                    "uncertain",
                    "other",
                    "none",
                ],
                0,
            )
        )
        for q in data:
            pair = [table[q["id"]][arm][k] for k in d.ORDERS]
            c["correct"] += pair.count(expected(q))
            c["stable"] += int(pair[0] == pair[1] == expected(q))
            c["changed"] += int(pair[0] != pair[1])
            c["none"] += pair.count("none")
            if expected(q) == "timing":
                hit = int(pair.count("timing") == 2)
                c[q["need"]] += hit
                c["twice"] += hit
            elif "timing" in pair:
                c["bad"] += 1
                c[q["need"] if q["need"] in ("personal", "uncertain") else "other"] += 1
        scores[arm] = dict(c)
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", choices=PINS)
    args = parser.parse_args()
    print("First panel", dict(Counter(audit().values())))
    if args.measure:
        table = classify(measure(args.measure), args.measure)
        print(
            args.measure,
            report(table),
            "identical decisions",
            table == load(args.measure),
        )
    else:
        for key in PINS:
            print(key, report(load(key)))


if __name__ == "__main__":
    main()
