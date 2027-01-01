"""Trusted, bounded KR store fixture. Compare information content and markup separately."""

import json
import re

MODES = ("product", "plain", "second", "terms", "flex", "json")
TAG = '<script type="application/json" id="shipping">'
END = "</script>"
TEMPLATES = (
    "한국 배송비 {}원 · 쿠폰 적용 {} {}원부터 무료",
    "한국 · 배송 {}원 · 쿠폰 사용 {} 합계가 {}원 이상이면 면제",
)


def valid(v):
    return (
        type(v) is dict
        and set(v) == {"fee", "minimum", "before_coupon"}
        and all(type(v[k]) is int and 0 <= v[k] <= 150000 for k in ("fee", "minimum"))
        and type(v["before_coupon"]) is bool
    )


def line(v, index):
    return TEMPLATES[index].format(
        f"{v['fee']:,}", "전" if v["before_coupon"] else "후", f"{v['minimum']:,}"
    )


def emit(mode, state, alternate):
    v = state["terms"]
    if not (
        mode in MODES
        and valid(v)
        and state["price"] == 100000
        and state["stock"] is True
    ):
        raise ValueError("different fixture")
    html = state["price_html"]
    if mode in ("terms", "flex", "json"):
        html += "<p>" + line(v, int(alternate)) + "</p>"
    if mode == "json":
        html += TAG + json.dumps(v, sort_keys=True, separators=(",", ":")) + END
    return html


def parse(mode, html):
    if type(html) is not str or len(html) > 2048:
        return None
    visible, tag, raw = html.partition(TAG)
    if tag:
        if mode != "json" or not raw.endswith(END):
            return None
        try:
            v = json.loads(raw[: -len(END)])
        except (ValueError, RecursionError):
            return None
        if (
            valid(v)
            and json.dumps(v, sort_keys=True, separators=(",", ":")) + END == raw
            and any(visible.endswith("<p>" + line(v, i) + "</p>") for i in range(2))
        ):
            return v
        return None
    if mode in ("flex", "terms"):
        for i in range(2 if mode == "flex" else 1):
            pattern = TEMPLATES[i].format(r"([0-9,]+)", "(전|후)", r"([0-9,]+)")
            m = re.search(r"<p>" + pattern + r"</p>\Z", html)
            if m:
                try:
                    v = {
                        "fee": int(m[1].replace(",", "")),
                        "minimum": int(m[3].replace(",", "")),
                        "before_coupon": m[2] == "전",
                    }
                except ValueError:
                    continue
                if valid(v) and line(v, i) == m[0][3:-4]:
                    return v
    return None


def choose(mode, rev, html):
    if mode not in MODES or type(rev) is not int or rev not in (1, 2):
        raise ValueError("unknown lab signal")
    if mode == "second" and rev == 1:
        return "wait"
    v = parse(mode, html)
    if v is not None:
        basis = 100000 if v["before_coupon"] else 90000
        if basis < v["minimum"] and 90000 + v["fee"] > 100000:
            return "skip"
    return "quote"
