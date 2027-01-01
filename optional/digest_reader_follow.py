"""Order-only controls, MIME alternatives and matching the shared local bulletin exercise."""

import argparse
import base64
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path

from pao.core import require
from tools import digest, offer_line

from . import digest_panel as panel
from . import digest_reader as dr
from . import inbox_reader as lab

RESULT = dr.RESULT.with_name("digest-reader-follow.json")
DEADLINE = int(datetime.fromisoformat(dr.STOP).timestamp())
ORDER = ("inline", "tail", "head")
ALTS = ("line", "table", "shared", "varied")
WORDS = ("{} items", "{} items.", "{} products", "{}개 상품")
CASES = panel.BASE + panel.SMALL


def specs():
    for enc in dr.CTES:
        for i, _ in enumerate(CASES):
            for mode in digest.FORMATS:
                yield "exercise", i, mode, enc
        for n in dr.SIZES:
            for mode in ORDER + ALTS:
                yield "layout", n, mode, enc
        for n in (1, 12, 192, 768):
            for phrase in WORDS:
                yield "summary", n, phrase, enc


def item_lines(n, varied=False):
    for i in range(1, n + 1):
        if varied:
            yield offer_line.parts(
                dr.code(i), 100000 + i, dr.STOP.replace("18:04:", f"18:{i % 60:02}:")
            )
        else:
            yield dr.item(i)


def text(spec):
    group, n, mode, _ = spec
    if group == "exercise":
        # Use the public renderer and preserve every CRLF through the SMTP encoder.
        body = digest.render(panel.publication(CASES[n], DEADLINE), mode)
        require(body.endswith("\r\n"))
        return body[:-2].replace("\r\n", "\n"), False, None
    if group == "summary":
        return mode.format(n), True, "\n".join(dr.lines("sale_html", n)[1])
    offers = list(item_lines(n, mode == "varied"))
    words = ["<p>" + data["line"] + "</p>" for data in offers]
    markup = [data["script"] for data in offers]
    inline = "\n".join(w + m for w, m in zip(words, markup, strict=True))
    if mode in ORDER:
        body = {
            "inline": inline,
            "tail": "\n".join(words) + "".join(markup),
            "head": "".join(markup) + "\n".join(words),
        }[mode]
        require(len(inline) == len(body))
        return body, False, None
    if mode == "varied":
        rows = ["SKU,KRW,Ends"] + [
            f"{dr.code(i)},{100000 + i}," + d["line"].split("Ends ")[1]
            for i, d in enumerate(offers, 1)
        ]
    else:
        head, data = dr.lines("sale_" + mode, n)
        rows = head + data
    return "\n".join(rows), True, inline


def build(spec):
    body, plain, other = text(spec)
    return dr.fixture(body, spec[3], plain, other)


def reference(spec, msg, decoded):
    expected = lab.preferred(msg, decoded)
    group, _, _, cte = spec
    if group == "summary" and cte == "base64" and decoded:
        raw = expected["body"]
        chars = "".join(raw.split())
        if re.fullmatch("[A-Za-z0-9]+", chars) and len(chars) % 4 != 1:
            again = base64.b64decode(chars + "=" * (-len(chars) % 4), validate=True)
            # Go's JSON writer maps each invalid byte to one replacement.
            value = again.decode("utf8", "surrogateescape")
            clean = "".join(
                "\ufffd" if 0xDC80 <= ord(c) <= 0xDCFF else c for c in value
            )
            return {"body": clean, "truncated": False, "length": len(again)}
    return expected


def count_layout(n, mode, value):
    if mode in ORDER:
        want = list(item_lines(n))
        words = set(re.findall(r"<p>([^<]+)</p>", value))
        scripts = {m[0] for m in lab.SCRIPT.finditer(value)}
        visible = {i for i, d in enumerate(want) if d["line"] in words}
        typed = {i for i, d in enumerate(want) if d["script"] in scripts}
        return {
            "words": len(visible),
            "json": len(typed),
            "both": len(visible & typed),
            "either": len(visible | typed),
        }
    head = 2 if mode == "shared" else 0 if mode == "line" else 1
    target = text(("layout", n, mode, None))[0].splitlines()
    parts = value.splitlines()
    require(parts[:head] == target[:head])
    kept = sum(a == b for a, b in zip(parts[head:], target[head:]))
    return {"words": kept, "json": 0, "both": 0, "either": kept}


def score(spec, body, mapped):
    group, n, mode, cte = spec
    require(mapped == lab.PLAIN + body["body"])
    value = mapped.removeprefix(lab.PLAIN)
    row = {
        "group": group,
        "id": n,
        "mode": mode,
        "cte": cte,
        "bytes": body["length"],
        "cut": body["truncated"],
    }
    if group == "summary":
        return row | {
            "preserved": value == mode.format(n) + "\r\n",
            "replacement": "\ufffd" in value,
        }
    if group == "layout":
        return row | count_layout(n, mode, value)
    case = CASES[n]
    want = digest.render(panel.publication(case, DEADLINE), mode)
    require(value == want[: lab.CAP] and case[2] == lab.CAP)
    watch = panel.group(case)[1]
    seen = panel.decide(mode, value, lab.CAP, watch)
    require(seen == panel.decide(mode, want, lab.CAP, watch))
    return row | {"visible": seen["visible"], "found": seen["candidate"] == panel.SKU}


def run(reader=None):
    cases = list(specs())
    msgs = [build(s) for s in cases]
    reference_meta = json.loads(dr.RESULT.read_bytes())
    meta = {k: reference_meta[k] for k in ("batches", "limit", "node", "openclaw")}
    report = meta | {"gogcli": lab.GOG}
    for label, decoded in (("decoded", True), ("encoded", False)):
        bodies = [reference(s, m, decoded) for s, m in zip(cases, msgs, strict=True)]
        if reader:
            config, observed, texts = dr.actual_chain(msgs, reader, decoded)
            require(config == meta and len(observed) == len(bodies))
            for s, b, actual in zip(cases, bodies, observed, strict=True):
                require(b == actual, f"Unexpected selection for {s}")
        else:
            texts = [lab.PLAIN + b["body"] for b in bodies]
        report[label] = [
            score(s, b, t) for s, b, t in zip(cases, bodies, texts, strict=True)
        ]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    require(not args.measure or args.archive)
    reference_data = run()
    if args.archive:
        path = args.archive.resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            actual = run(lab.exe(path, path.parent, Path(tmp)))
            require(reference_data == actual)
            if args.measure:
                with RESULT.open("xb") as dst:
                    dst.write(lab.canonical(actual))
    require(lab.canonical(reference_data) == RESULT.read_bytes())
    print(
        len(reference_data["decoded"]),
        "additional synthetic messages with two transfer representations",
    )
    for mode in digest.FORMATS:
        rows = [
            r
            for r in reference_data["decoded"]
            if r["group"] == "exercise"
            and r["mode"] == mode
            and r["cte"] == dr.CTES[0]
            and r["id"] < len(panel.BASE)
        ]
        print(
            mode,
            min(r["visible"] for r in rows),
            max(r["visible"] for r in rows),
            sum(r["found"] for r in rows),
            len(rows),
        )


if __name__ == "__main__":
    main()
