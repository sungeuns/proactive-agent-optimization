"""A conservative follow-up on alert proposals. This never activates a watch."""

import argparse
import hashlib
import json
import re
import unicodedata

from optional.intent import LABELS, MODELS, ROOT, RUBRIC, SOURCE, route, score
from pao.core import require

TRANSFER = SOURCE.with_name("requests-transfer.jsonl")
# Evidence of a concrete deadline and a trigger. Only a screen for missing terms.
# These patterns cannot establish which item, price, time zone, currency or
# quantity the user meant. A confirmation form must resolve those separately.
DEADLINE = re.compile(
    r"\b(today|tonight|tomorrow|weekend|midnight|noon|this week|this month|next week|next month)\b"
    r"|\b(mon|tue|wed|thu|fri|sat|sun)(day|sday|nesday|rsday|urday)?\b"
    r"|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* +[0-9]"
    r"|\b(\d+|one|two|three|four|five|six|seven|ten|a|an) +(min(ute)?s?|hours?|hrs?|days?|weeks?|months?)\b"
    r"|(?<!\d)[0-9]{1,2}[/:~-][0-9]{1,2}(?!\d)|[0-9] *(am|pm)\b"
    r"|오늘|내일|모레|주말|주중|이번 *[주달]|다음 *[주달]|이달|월말|자정|정오|사흘|하루|이틀|일주일|일주|보름|한 *달|[월화수목금토일]요일"
    r"|\d+ *(?:일|시|분|주|시간|개월|달)|[한두세네다섯] *(?:시간|주|달)"
)
TRIGGER = re.compile(
    r"[$£€¥₩] *[0-9]|[0-9] *(?:%|퍼센트|만|천|백|원|달러|유로|엔|usd|won|eur|krw|dollars?|bucks?|pounds?|euros?)"
    r"|(?:under|below|at most|less than|drops? to|usd|krw|eur|over) +[0-9]"
    r"|재입고|다시 *입고|입고되|입고 *되|재고가? *(?:들어|생|풀)|취소 *표|빈자리|자리.*(?:나면|생기|풀리)"
    r"|\b(?:restock|back in stock|available|availability|returns? to stock|on sale again|opens? up|in stock|comes? back)\b|restocked"
)
STOP = re.compile(
    r"\b(?:stop|unsubscribe|disable|remove|turn off|cancel|delete|no more|switch off)\b|그만|중단|꺼 *줘|꺼 *주|취소(?! *표)|해제|끊어|보내지 *마|삭제|해지"
)
ALERT = re.compile(
    r"\b(?:alerts?|watches|tracking|notifications?|notifying|notices?|pings?|reminders?|monitoring|updates?)\b|감시|알림|알리지|알려주지|통지|푸시|가격 *추적|모니터링"
)
QUOTE = re.compile('[“”"「」‘’]|translate|translation|번역|문장|인용')


def screen(text, proposal):
    require(proposal in LABELS)
    text = " ".join(unicodedata.normalize("NFKC", text).lower().split())
    if ALERT.search(text) and STOP.search(text) and not QUOTE.search(text):
        # Review the scope of a possible stop. No automatic deletion or grant.
        return "REVOKE"
    if proposal == "WATCH" and not (DEADLINE.search(text) and TRIGGER.search(text)):
        return "ASK"
    return proposal


def analyze(rows, labels):
    require(len(rows) == len(labels))
    screened = [screen(r["message"], p) for r, p in zip(rows, labels)]
    return {
        "before": score(rows, labels),
        "after": score(rows, screened),
        "fixed": sum(
            a != r["expected"] == b for r, a, b in zip(rows, labels, screened)
        ),
        "regressed": sum(
            a == r["expected"] != b for r, a, b in zip(rows, labels, screened)
        ),
        "screened": screened,
    }


def evaluate(model):
    prior = json.loads((ROOT / "results" / f"intent-{model}.json").read_text())
    dev = [json.loads(line) for line in SOURCE.read_text(encoding="utf8").splitlines()]
    rows = [
        json.loads(line) for line in TRANSFER.read_text(encoding="utf8").splitlines()
    ]
    labels = []
    for i, row in enumerate(rows, 1):
        label, revision = route(row["message"], RUBRIC, model)
        require(prior["runtime"] == revision)
        labels.append(label)
        if i % 16 == 0:
            print(model, i, flush=True)
    report = {
        "synthetic": True,
        "model": model,
        "runtime": prior["runtime"],
        "rubric_sha256": prior["prompt_sha256"]["criteria"],
        "transfer_sha256": hashlib.sha256(TRANSFER.read_bytes()).hexdigest(),
        "ids": [r["id"] for r in rows],
        "labels": labels,
        "dev": analyze(dev, prior["labels"]["criteria"]),
        "transfer": analyze(rows, labels),
    }
    result = ROOT / "results" / f"guard-{model}.json"
    result.write_text(json.dumps(report, indent=2) + "\n")
    for k in ("dev", "transfer"):
        print(
            k,
            [
                (
                    r,
                    report[k][r]["correct"],
                    report[k][r]["false_watch"],
                    report[k][r]["missed_stop"],
                )
                for r in ("before", "after")
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=MODELS)
    evaluate(parser.parse_args().model)
