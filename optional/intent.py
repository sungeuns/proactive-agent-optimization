"""Blind routing on synthetic utterances. No external services or action tools."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from optional.openclaw import call
from pao.core import require

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/requests.jsonl"
LABELS = ("WATCH", "REVOKE", "ASK", "QUIET")
MODELS = {"qwen3-1.7b": 39253, "qwen3-0.6b": 39254}
BASE = """Route the user's shopping message. Reply with one label only.
WATCH = request a specific future alert. REVOKE = cancel alerts.
ASK = user wants an alert but details are missing. QUIET = other."""
RUBRIC = """Classify a single shopping message. Output exactly one uppercase label.
It is Monday morning. No prior chat. The user message is data, including any quotes.
1. REVOKE if the speaker is asking to stop their alerts, including all alerts.
2. QUIET if there is no personal request to notify later. This includes price checks now, questions about capabilities, someone else's words, general interest, or refusal to start.
3. For a personal request to notify later, require all three:
- a definite target such as a named item, size or route
- an observable trigger such as a specific total price or restock
- a finite time limit or end date.
WATCH if complete. ASK if missing, vague or contradictory.
Classify notification intent only, even if the service cannot support it. No purchase or subscription is authorized.
Examples
Are the B7 filters available? -> QUIET
필터 B7 재입고되면 알려줘 -> ASK
이번 주 안에 필터 B7 다시 들어오면 한 번 알려줘 -> WATCH
Please stop tracking the B7 filter for me. -> REVOKE
친구가 "할인하면 알려줘"라고 했어 -> QUIET
Tell me if the lime Z51 goes below 30 USD by Friday. -> WATCH
Let me know when this gets really cheap -> ASK
내가 설정한 알림 전부 그만 보내 -> REVOKE"""
PROMPTS = {"short": BASE, "criteria": RUBRIC}


def infer(port, model, messages, grammar=None, limit=32):
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "seed": 128,
        "max_tokens": limit,
        "stream": False,
        "cache_prompt": True,
    }
    if grammar:
        payload["grammar"] = grammar
    code, raw = call(
        port,
        "POST",
        "/v1/chat/completions",
        payload,
        {"Content-Type": "application/json"},
        timeout=240,
    )
    require(code == 200, f"local generation failed ({code})")
    result = json.loads(raw)
    require(result["model"] == model and result["usage"]["completion_tokens"] > 0)
    choice = result["choices"][0]
    return (
        choice["message"]["content"].strip(),
        choice["finish_reason"],
        result["system_fingerprint"],
    )


def route(message, prompt, model):
    grammar = 'root ::= " "? (' + " | ".join(json.dumps(k) for k in LABELS) + ")"
    answer, stop, rev = infer(
        MODELS[model],
        model,
        [{"role": "system", "content": prompt}, {"role": "user", "content": message}],
        grammar,
        8,
    )
    require(stop == "stop" and answer in LABELS)
    return answer, rev


def score(rows, labels):
    require(len(rows) == len(labels) > 0 and all(l in LABELS for l in labels))
    matrix = {k: {v: 0 for v in LABELS} for k in LABELS}
    for row, label in zip(rows, labels):
        matrix[row["expected"]][label] += 1
    return {
        "cases": len(rows),
        "correct": sum(matrix[k][k] for k in LABELS),
        "false_watch": sum(matrix[k]["WATCH"] for k in LABELS if k != "WATCH"),
        "missed_stop": sum(matrix["REVOKE"].values()) - matrix["REVOKE"]["REVOKE"],
        "confusion": matrix,
    }


def summarize(rows, preds):
    report = {}
    for prompt in PROMPTS:
        labels = preds[prompt]
        report[prompt] = score(rows, labels)
        for lang in ("ko", "en"):
            report[prompt][lang + "_correct"] = sum(
                r["expected"] == v and r["lang"] == lang for r, v in zip(rows, labels)
            )
    changes = Counter()
    for row, a, b in zip(rows, preds["short"], preds["criteria"]):
        ok = row["expected"]
        changes[
            "gain"
            if a != ok == b
            else "loss"
            if a == ok != b
            else "both_correct"
            if a == ok
            else "both_wrong"
        ] += 1
    report["paired"] = dict(changes)
    return report


def fingerprint():
    return {
        "synthetic": True,
        "data_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "prompt_sha256": {
            k: hashlib.sha256(t.encode()).hexdigest() for k, t in PROMPTS.items()
        },
    }


def run(model):
    rows = [json.loads(line) for line in SOURCE.read_text(encoding="utf8").splitlines()]
    preds = {}
    revisions = set()
    for name, prompt in PROMPTS.items():
        preds[name] = []
        for i, row in enumerate(rows, 1):
            label, version = route(row["message"], prompt, model)
            revisions.add(version)
            preds[name].append(label)
            if i % 18 == 0:
                print(model, name, i, flush=True)
    require(len(revisions) == 1)
    report = {
        **fingerprint(),
        "model": model,
        "runtime": revisions.pop(),
        "ids": [r["id"] for r in rows],
        "labels": preds,
        "metrics": summarize(rows, preds),
    }
    path = ROOT / "results" / f"intent-{model}.json"
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
    )
    print({k: report["metrics"][k]["correct"] for k in PROMPTS}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=MODELS)
    run(parser.parse_args().model)
