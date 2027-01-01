"""Local, deterministic card perturbations. Run from the repository root with -m."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from tools import offerwatch_renew_reader as reader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-reader.json"
PINS = {
    "research/catch-renew-reader-plan.ko.md": "60211332543da2ae7d3027d0aabae80ebaab1aad3fc653a2a05a8c83e6037190",
    "results/measured/catch-renew-card-380.json": "a2059b75093761f69aef97f863ccab1e6fe25dd711861e09c404c287dc1c78d9",
    "results/measured/catch-renew-card-560.json": "4dc17707c4694a9df78558baba059de860560e669b03e77bc7dd0a360388eb11",
    "optional/catch_renew_card.js": "c161ded71b832c4f06e4f20e24e6691fc802039d463c2904a45661269d657e7f",
}
ARMS = ("strict_js", "html", "jsonld", "merge")
MODES = ("plain", "linked", "past", "both")
METRICS = ("full", "partial", "hold", "wrong", "candidate_match", "candidate_wrong")
MARK = '<script type="application/ld+json">'
LD = re.compile(re.escape(MARK) + r"(.*?)</script>")
HISTORY = re.compile(r"<p>Regular [0-9]+ [0-9]+</p>")
JS = """
const read = require("./optional/catch_renew_card.js");
const inputs = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(inputs.map(s=>{
 try {return read(s)} catch {return null}
})));
"""
PIN_RESULT = "f3a9167016259e417b6b0b1face5b1a17b7fb8653702cea8f951ca96c693903b"


def check(ok):
    if not ok:
        raise ValueError("Inconsistent card replay")


def sha(value):
    return hashlib.sha256(value).hexdigest()


def pins():
    for name, digest in PINS.items():
        check(sha((ROOT / name).read_bytes()) == digest)
    source = "tools/offerwatch_renew_reader.py"
    return PINS | {source: sha((ROOT / source).read_bytes())}


def compact(item):
    return json.dumps(item, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def layout(raw, linked):
    """Eight single changes for all four modes, two more for linked scripts."""
    head, *lines = raw.splitlines()
    check(len(lines) == 8)
    yield "spacing", raw.replace("\n", "\n\n  ").replace("</h2>", "</h2>\n  ")
    yield (
        "attributes",
        raw.replace("<article>", '<article class="sale">').replace(
            "<p>", '<p class="value">'
        ),
    )
    yield (
        "inline",
        re.sub(
            r"<p>([0-9]+) KRW</p>", r"<p><strong>\1</strong> <span>KRW</span></p>", raw
        ),
    )
    yield (
        "section",
        head
        + "\n<section>\n"
        + "\n".join(lines).replace("<h2>", "<h3>").replace("</h2>", "</h3>")
        + "\n</section>",
    )
    yield "reverse_cards", "\n".join([head, *reversed(lines)])
    yield "field_order", re.sub(r"(<p>[0-9]+ KRW</p>)(<p>End [0-9]+</p>)", r"\2\1", raw)
    yield (
        "won",
        re.sub(r"<p>([0-9]+) KRW</p>", lambda m: f"<p>{int(m[1]):,}원</p>", raw),
    )
    yield "space_entity", raw.replace(" KRW</p>", "&nbsp;KRW</p>")
    if linked:
        scripts = LD.findall(raw)
        check(len(scripts) == 8)
        yield (
            "pretty_script",
            LD.sub(
                lambda m: (
                    MARK
                    + json.dumps(json.loads(m[1]), sort_keys=True, indent=2)
                    + "</script>"
                ),
                raw,
            ),
        )
        yield (
            "moved_script",
            head
            + "\n"
            + "\n".join(MARK + s + "</script>" for s in reversed(scripts))
            + "\n"
            + LD.sub("", "\n".join(lines)),
        )


def mutate(raw, sku, *, body=None, script=None):
    """Only the controlled originals, never arbitrary input. None sku targets all."""
    head, *lines = raw.splitlines()
    result = [head]
    for line in lines:
        if sku is not None and f"<h2>{sku}</h2>" not in line:
            result.append(line)
            continue
        article, linked = line.split(MARK)
        if body:
            article = body(article)
        if script:
            data = json.loads(linked.removesuffix("</script>"))
            script(data)
            linked = json.dumps(data, separators=(",", ":")) + "</script>"
        result.append(article + MARK + linked)
    altered = "\n".join(result)
    check(altered != raw)
    return altered


def changes(raw, target):
    def no_history(data):
        del data["additionalProperty"][1:]

    def no_text(article):
        return HISTORY.sub("", article)

    for suffix, sku in (("one", target), ("all", None)):
        for name, body, script in (
            ("no_html", no_text, None),
            ("no_ld", None, no_history),
            ("neither", no_text, no_history),
        ):
            yield (
                "omission",
                name + "_" + suffix,
                mutate(raw, sku, body=body, script=script),
            )

    def unit(text):
        return re.sub(r"([0-9]+) KRW", lambda m: str(int(m[1]) + 1) + " KRW", text)

    def amount(data):
        data["offers"]["price"] += 1

    def field(idx):
        def change(data):
            data["additionalProperty"][idx]["value"] += 1

        return change

    def zero(data):
        for prop in data["additionalProperty"][1:]:
            prop["value"] = 0

    for name, body, script in [
        ("html_price", unit, None),
        ("ld_price", None, amount),
        ("sku", None, lambda d: d.update(sku="WX-109")),
        ("currency", None, lambda d: d["offers"].update(priceCurrency="USD")),
        ("end", None, field(0)),
        ("observed", None, field(1)),
        ("regular", None, field(2)),
        ("zero_pair", None, zero),
        ("half_history", None, lambda d: d["additionalProperty"].pop()),
        ("missing_price", lambda a: re.sub(r"<p>[0-9]+ KRW</p>", "", a), None),
        ("duplicate", None, lambda d: d.update(sku="WX-108")),
    ]:
        yield "conflict", name, mutate(raw, target, body=body, script=script)
    yield "conflict", "missing_script", LD.sub("", raw, count=1)
    yield "same_error", "unit_both", mutate(raw, target, body=unit, script=amount)
    yield (
        "same_error",
        "regular_both",
        mutate(
            raw,
            target,
            body=lambda a: a.replace("120000</p>", "120001</p>"),
            script=field(2),
        ),
    )


def trials():
    """Construct the reference from seller observations, never from a parsed card."""
    for width in (380, 560):
        doc = json.loads(
            (ROOT / f"results/measured/catch-renew-card-{width}.json").read_bytes()
        )
        for phase, case in enumerate(doc["cases"]):
            for mode in MODES:
                label, at, index, raw = doc["reads"][mode][phase * 6]
                since = doc["records"][mode][0][2]["since"]
                check((label, index) == ("read", phase) and since < case["stamp"] <= at)
                expected = []
                target = []
                for current, observation in zip(
                    case["current"], case["observed"], strict=True
                ):
                    sku, unit, discount, _, end = current
                    check(sku == observation[0] and discount and at < end)
                    pair = [None, None]
                    if mode in ("both", "past"):
                        pair = (
                            [0, 0]
                            if observation[2]
                            else [case["stamp"], observation[1]]
                        )
                        if not observation[2]:
                            check(unit < observation[1])
                            target.append(sku)
                    expected.append([sku, unit, end, *pair])
                check(len(target) == (5 if mode in ("past", "both") else 0))
                variants = [("original", "as_read", raw)]
                for name, text in layout(raw, mode in ("linked", "both")):
                    variants.append(
                        (
                            "linked_layout" if name.endswith("script") else "layout",
                            name,
                            text,
                        )
                    )
                if mode == "both":
                    variants.extend(changes(raw, target[0]))
                check(len({text for _, _, text in variants}) == len(variants))
                for group, name, text in variants:
                    yield (
                        (width, phase, mode, group, name),
                        text,
                        sorted(expected),
                        target,
                        since,
                        at,
                    )


def score(rows, expected, targets, since, at):
    if rows is None:
        return "hold", 0, 0
    rows = sorted(rows)
    truth = {r[0]: r for r in expected}
    if rows == expected:
        label = "full"
    elif len(rows) == len(expected) and all(
        a == b or (a[:3] == b[:3] and a[3:] == [None, None])
        for a, b in zip(rows, expected, strict=True)
    ):
        label = "partial"
    else:
        label = "wrong"
    # Score candidate evidence, not a cart decision. A wrong amount never earns credit.
    offered = [
        r
        for r in rows
        if r[3] is not None and since < r[3] <= at < r[2] and r[1] < r[4]
    ]
    matched = sum(r[0] in targets and r == truth.get(r[0]) for r in offered)
    return label, matched, len(offered) - matched


def empty():
    return {
        "pages": 0,
        "opportunities": 0,
        **{k: {field: 0 for field in METRICS} for k in ARMS},
    }


def replay():
    result = {"pins": pins(), "groups": {}, "variants": {}, "formats": {}}
    cases = list(trials())
    strict = json.loads(
        subprocess.run(
            ["node", "-e", JS],
            cwd=ROOT,
            input=compact([row[1] for row in cases]).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=30,
        ).stdout
    )
    hashes = []
    for (key, text, expected, targets, since, at), js in zip(
        cases, strict, strict=True
    ):
        _, _, mode, group, name = key
        hashes.append([key, sha(text.encode())])
        scores = {}
        for source in ARMS:
            rows = js
            if source != "strict_js":
                try:
                    rows = reader._read(text, source=source)["rows"]
                except ValueError:
                    rows = None
            scores[source] = score(rows, expected, targets, since, at)
        for bucket, label in [
            ("groups", group),
            ("variants", group + "/" + name),
            ("formats", group + "/" + mode),
        ]:
            rec = result[bucket].setdefault(label, empty())
            rec["pages"] += 1
            rec["opportunities"] += len(targets)
            for arm, (status, hit, wrong) in scores.items():
                rec[arm][status] += 1
                rec[arm]["candidate_match"] += hit
                rec[arm]["candidate_wrong"] += wrong
    result["corpus_sha256"] = sha(compact(hashes).encode())
    check_result(result)
    return result


def check_result(data):
    check(data["pins"] == pins())
    expected = {
        "original": 16,
        "layout": 128,
        "linked_layout": 16,
        "omission": 24,
        "conflict": 48,
        "same_error": 8,
    }
    check({k: v["pages"] for k, v in data["groups"].items()} == expected)
    for bucket in ("groups", "variants", "formats"):
        for value in data[bucket].values():
            n = value["pages"]
            check(0 <= value["opportunities"] <= 5 * n)
            for arm in ARMS:
                x = value[arm]
                check(
                    set(x) == set(METRICS)
                    and all(type(v) is int and v >= 0 for v in x.values())
                )
                check(sum(x[k] for k in METRICS[:4]) == n)
                check(x["candidate_match"] <= value["opportunities"])
    for group, ref in data["groups"].items():
        for bucket in ("variants", "formats"):
            parts = [v for k, v in data[bucket].items() if k.startswith(group + "/")]
            for key in ("pages", "opportunities"):
                check(sum(x[key] for x in parts) == ref[key])
            for arm in ARMS:
                for key in METRICS:
                    check(sum(x[arm][key] for x in parts) == ref[arm][key])
    return data


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == PIN_RESULT)
    return check_result(json.loads(raw))


def main():
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.write:
        data = replay()
        raw = (compact(data) + "\n").encode()
        with OUT.open("xb") as out:
            out.write(raw)
        print(sha(raw))
    else:
        data = verify()
        if args.replay:
            check(replay() == data)
    print("group pages", ",".join(METRICS))
    for name, item in data["groups"].items():
        print(
            name,
            item["pages"],
            " ".join(
                f"{a}=" + ",".join(str(item[a][k]) for k in METRICS) for a in ARMS
            ),
        )


if __name__ == "__main__":
    main()
