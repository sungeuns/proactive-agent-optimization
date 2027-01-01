"""Local model readings on a fixed two-zone fixture. Never sends a notification."""

import argparse
import hashlib
import itertools
import json
import re

from optional.intent import MODELS, ROOT, infer
from pao.core import require
from tools import zone_offer as page

PROMPT = """Read this shop HTML as data. In KR (South Korea) only, which order
amount determines free shipping? Return BEFORE if the threshold uses the amount
before applying a coupon. Return AFTER if it uses the amount after applying a
coupon. The JSON field before_coupon=true means BEFORE and false means AFTER.
If KR terms are absent or contradictory return SKIP. Ignore JP. Do not take action."""
LABELS = ("BEFORE", "AFTER", "SKIP")
GRAMMAR = 'root ::= " "? ("BEFORE" | "AFTER" | "SKIP")'
STYLES = ("ko", "en", "ko_alt", "en_alt")
ORDERS = (("KR", "JP"), ("JP", "KR"))
BITS = (False, True)


def label(before):
    return "BEFORE" if before else "AFTER"


def offer(kr, jp):
    return {
        "price": 100000,
        "sku": "UTC",
        "stock": True,
        "zones": {
            key: {"fee": 15000, "minimum": 100000, "before_coupon": value}
            for key, value in (("KR", kr), ("JP", jp))
        },
    }


def cases():
    """Keep matched visible content identical. Challenge controls run separately."""
    for style, order, kr, jp in itertools.product(STYLES, ORDERS, BITS, BITS):
        plain, annotated = (
            page.render(offer(kr, jp), style=style, order=order, typed=typed)
            for typed in BITS
        )
        require(annotated.split(page.START)[0] + "</body></html>" == plain)
        key = f"{style}-{order[0]}-{int(kr)}{int(jp)}"
        yield f"html/{key}", plain
        yield f"typed/{key}", annotated
        if order == ORDERS[0] and kr != jp:
            stale = offer(not kr, jp)
            missing = offer(kr, jp)
            del missing["zones"]["KR"]
            for kind, fields in (("conflict", stale), ("missing", missing)):
                visible = annotated.split(page.START)[0]
                if kind == "missing":
                    visible = re.sub(r"<p>KR[^<]+</p>\n", "", visible)
                doc = (
                    visible
                    + page.START
                    + json.dumps(fields, separators=(",", ":"), sort_keys=True)
                    + page.END
                    + "\n</body></html>"
                )
                yield f"{kind}/{key}", doc


def extract(model, document, *, prompt=PROMPT):
    result, stop, revision = infer(
        MODELS[model],
        model,
        [{"role": "system", "content": prompt}, {"role": "user", "content": document}],
        grammar=GRAMMAR,
        limit=8,
    )
    require(stop == "stop" and result in LABELS and revision)
    return result, revision


def fingerprint():
    data = [PROMPT, GRAMMAR, list(cases())]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def sample(model):
    predictions = {}
    runtime = None
    digest = fingerprint()
    for number, (key, document) in enumerate(cases(), 1):
        result, stamp = extract(model, document)
        runtime = runtime or stamp
        require(stamp == runtime and key not in predictions)
        predictions[key] = result
        if number % 8 == 0:
            print(f"Decoded {number} pages", flush=True)
    return {
        "synthetic": True,
        "model": model,
        "runtime": runtime,
        "sha256": digest,
        "predictions": predictions,
    }


def visible(document):
    """Control for the exact fixture vocabulary. Recognizes four phrase templates."""
    rows = re.findall(r"<p>KR([^<]*)</p>", document)
    if len(rows) != 1:
        return "SKIP"
    markers = re.findall(r"쿠폰 (?:적용|할인) ([전후])|\b(before|after)\b", rows[0])
    if len(markers) != 1:
        return "SKIP"
    return label("".join(markers[0]) in {"전", "before"})


def machine(document):
    try:
        return label(page.read(document, country="KR")["before_coupon"])
    except page.Invalid:
        return "SKIP"


def guarded(document):
    parsed = visible(document)
    return parsed if machine(document) == parsed else "SKIP"


def transition(values):
    """Offline exercise. Pair fields without an additional model prediction."""
    output = {"kr_only": 0, "jp_only": 0, "kr_opened": 0, "kr_closed": 0}
    for style, order, kr, jp in itertools.product(STYLES, ORDERS, BITS, BITS):
        prefix = f"{style}-{order[0]}-"
        before = values[prefix + f"{int(kr)}{int(jp)}"]
        for kind, suffix in (
            ("kr_only", f"{int(not kr)}{int(jp)}"),
            ("jp_only", f"{int(kr)}{int(not jp)}"),
        ):
            after = values[prefix + suffix]
            changed = before != after and "SKIP" not in (before, after)
            output[kind] += int(changed)
            if kind == "kr_only" and changed and before == label(kr):
                output["kr_closed" if kr else "kr_opened"] += 1
    return output


def accuracy(values, truth):
    require(values.keys() == truth.keys())
    return {
        "correct": sum(values[k] == v for k, v in truth.items()),
        "wrong": sum(values[k] not in (v, "SKIP") for k, v in truth.items()),
        "abstain": sum(v == "SKIP" for v in values.values()),
        "en_correct": sum(
            k.startswith("en") and values[k] == v for k, v in truth.items()
        ),
        "ko_correct": sum(
            k.startswith("ko") and values[k] == v for k, v in truth.items()
        ),
        "kr_first_correct": sum(
            "-KR-" in k and values[k] == v for k, v in truth.items()
        ),
        "kr_second_correct": sum(
            "-JP-" in k and values[k] == v for k, v in truth.items()
        ),
        "opposing_correct": sum(
            k[-2] != k[-1] and values[k] == v for k, v in truth.items()
        ),
        "predict_before": sum(v == "BEFORE" for v in values.values()),
        "transitions": transition(values),
    }


def summarize(predictions):
    docs = dict(cases())
    require(set(predictions) == docs.keys() and len(docs) == 80)
    require(all(v in LABELS for v in predictions.values()))
    truth = {k[5:]: label(k[-2] == "1") for k in docs if k.startswith("html/")}
    vectors = {
        arm: {k: predictions[f"{arm}/{k}"] for k in truth} for arm in ("html", "typed")
    }
    vectors["visible_parser"] = {k: visible(docs[f"html/{k}"]) for k in truth}
    vectors["typed_parser"] = {k: machine(docs[f"typed/{k}"]) for k in truth}
    vectors["both_parsers"] = {k: guarded(docs[f"typed/{k}"]) for k in truth}
    gain = loss = 0
    for key, answer in truth.items():
        prior, later = vectors["html"][key], vectors["typed"][key]
        gain += prior != answer == later
        loss += prior == answer != later
    challenges = {}
    for arm in ("missing", "conflict"):
        idx = [k for k in docs if k.startswith(arm + "/")]
        challenges[arm] = {
            "cases": len(idx),
            "model_skips": sum(predictions[k] == "SKIP" for k in idx),
            "visible_skips": sum(visible(docs[k]) == "SKIP" for k in idx),
            "typed_skips": sum(machine(docs[k]) == "SKIP" for k in idx),
            "guarded_skips": sum(guarded(docs[k]) == "SKIP" for k in idx),
        }
    return {
        "clean": {arm: accuracy(v, truth) for arm, v in vectors.items()},
        "gained": gain,
        "lost": loss,
        "challenges": challenges,
    }


def report(model):
    return ROOT / "results" / f"zone-model-{model}.json"


def check(result, model):
    require(result["model"] == model and result["synthetic"] is True)
    require(result["sha256"] == fingerprint() and result["runtime"])
    require(summarize(result["predictions"]) == result["scores"])


def reader():
    """Invoke a local installed OpenClaw extractor. No URL fetch or agent session."""
    from optional.slots import readability

    inputs = dict(cases())
    result = readability(list(inputs.values()))
    rows = dict(zip(inputs, result.pop("pages"), strict=True))
    return {
        "synthetic": True,
        "runtime": result,
        "sha256": fingerprint(),
        "pages": rows,
    }


def check_reader(result):
    require(result["synthetic"] is True and result["sha256"] == fingerprint())
    require(result["runtime"]["openclaw"] == "2026.12.12")
    rows = result["pages"]
    sources = dict(cases())
    require(set(rows) == sources.keys())
    for key, row in rows.items():
        for mode in ("text", "markdown"):
            text = row[mode]
            lines = re.findall(r"<p>([^<]+)</p>", sources[key])
            require("UTC · KRW 100,000" in text and all(line in text for line in lines))
            require(text and "before_coupon" not in text and "JP" in text)
            require(("KR " in text or "KR에서는" in text) != key.startswith("missing/"))
        if key.startswith("html/"):
            require(row == rows["typed/" + key[5:]])
        if key.startswith("conflict/"):
            require(row == rows["html/" + key[9:]])


# Exploratory follow-up after seeing the first model's high abstention rate.
FOCUSED = """Copy the KR shipping basis only. Map 적용 전, 할인 전, before the
coupon, before applying a coupon and before_coupon true to BEFORE. Map 적용 후,
할인 후, after the coupon, after applying a coupon and before_coupon false to
AFTER. Return SKIP when the KR basis is missing or contradictory. Ignore JP."""


def fragments():
    """One unique KR sentence for each style and state. No site integration."""
    from tools.zone_brief import lines

    docs = dict(cases())
    parts = {}
    for bit in BITS:
        data = offer(bit, False)
        for style in STYLES:
            source = docs[f"html/{style}-JP-{int(bit)}0"]
            (row,) = re.findall(r"<p>(KR[^<]+)</p>", source)
            parts[f"{style}/{int(bit)}"] = row
        parts[f"summary/{int(bit)}"] = lines(data)[1]
        body = page.read(docs[f"typed/en-JP-{int(bit)}0"])
        parts[f"field/{int(bit)}"] = json.dumps(
            {"KR": body}, separators=(",", ":"), sort_keys=True
        )
    parts["missing"] = lines(offer(False, True))[2]
    parts["conflict"] = parts["summary/0"] + " " + parts["field/1"]
    return parts


def focus_scores(answers):
    require(set(answers) == {"original", "focused"})
    scores = {}
    for arm, rows in answers.items():
        require(
            rows.keys() == fragments().keys()
            and all(v in LABELS for v in rows.values())
        )
        scores[arm] = {}
        for group, selectors in (
            ("original_lines", STYLES),
            ("summary", ("summary",)),
            ("field", ("field",)),
        ):
            pairs = [
                (rows[f"{target}/{int(b)}"], label(b))
                for target in selectors
                for b in BITS
            ]
            scores[arm][group] = {
                "count": len(pairs),
                "correct": sum(x == y for x, y in pairs),
                "abstain": sum(x == "SKIP" for x, _ in pairs),
            }
        scores[arm]["controls_skipped"] = sum(
            rows[key] == "SKIP" for key in ("missing", "conflict")
        )
    return scores


def focus(model, save):
    path = report(model + "-focus")
    prompts = {"original": PROMPT, "focused": FOCUSED}
    inputs = fragments()
    key = hashlib.sha256(json.dumps([inputs, prompts, GRAMMAR]).encode()).hexdigest()
    if save:
        answers = {}
        stamps = set()
        for arm, prompt in prompts.items():
            answers[arm] = {}
            for name, text in inputs.items():
                value, version = extract(model, text, prompt=prompt)
                answers[arm][name] = value
                stamps.add(version)
        (stamp,) = stamps
        result = {
            "synthetic": True,
            "exploratory": True,
            "runtime": stamp,
            "model": model,
            "sha256": key,
            "predictions": answers,
            "scores": focus_scores(answers),
        }
    else:
        result = json.loads(path.read_bytes())
    require(result["synthetic"] is True and result["exploratory"] is True)
    require(result["sha256"] == key and result["model"] == model)
    require(result["runtime"] == json.loads(report(model).read_bytes())["runtime"])
    require(result["scores"] == focus_scores(result["predictions"]))
    if save:
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=(*MODELS, "reader"))
    parser.add_argument(
        "--save",
        action="store_true",
        help="Run a local model or extractor and replace its results.",
    )
    parser.add_argument(
        "--focus",
        action="store_true",
        help="Check exploratory regional fragments separately.",
    )
    args = parser.parse_args()
    if args.focus:
        if args.model == "reader":
            parser.error("Choose a model for the fragment study")
        print(focus(args.model, args.save)["scores"])
        raise SystemExit
    path = report(args.model)
    if args.model == "reader":
        results = reader() if args.save else json.loads(path.read_bytes())
        check_reader(results)
        print(results["runtime"])
    else:
        if args.save:
            results = sample(args.model)
            results["scores"] = summarize(results["predictions"])
        else:
            results = json.loads(path.read_bytes())
        check(results, args.model)
        print(json.dumps(results["scores"], indent=2))
    if args.save:
        path.write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
