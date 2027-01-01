"""Generate the local Korean six-arm comparison with verified inputs."""

import argparse
import json

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_window_overlap_run as audit
from . import lantern_latch_pulse_gap_window_overlap_run_kit as kit
from . import lantern_latch_pulse_gap_window_overlap_run_shop as shop
from .lantern_latch_pulse_http import ROOT, need

PAGE = ROOT / "docs" / (kit.STEM + ".ko.html")
BASE = kit.BASE


def table(display=None):
    shop_trial = display is not None
    label = "매장 실험 적시 표시 건수" if shop_trial else "관측 근거가 있는 검토 건수"
    parts = [
        f'<table aria-label="{label}"><thead><tr><th scope="col">판매자 자료</th><th scope="col">시작 때만</th><th scope="col">대기 허용</th></tr></thead><tbody>'
    ]
    for mode, heading in zip(
        audit.trial.MODES, ("현재가 HTML", "현재가 JSON", "이력 JSON"), strict=True
    ):
        parts.append(f'<tr><th scope="row">{heading}</th>')
        for policy in audit.trial.POLICIES:
            key = mode + "_" + policy
            value = ""
            if shop_trial:
                row = display[key]
                value = f"{row['timely']}/{row['eligible']}"
                key = "woo_" + key
            parts.append(f'<td id="{key}">{value}</td>')
        parts.append("</tr>")
    return "".join([*parts, "</tbody></table>"])


def render():
    result = audit.read()
    facts = {
        y: {"watches": p["meta"]["watches"], "delays": p["delays"]}
        for y, p in result["panels"].items()
    }
    observed = shop.grade(shop.read())
    template = BASE.with_suffix(".html").read_text()
    for tag, body in (
        ("__METHODS__", table()),
        ("__WOO__", table(observed["methods"])),
        ("__ENGINE__", BASE.with_suffix(".js").read_text().strip()),
        ("__CLIENT__", BASE.with_name(BASE.name + "_ui.js").read_text().strip()),
        ("__KIT__", feed.b64(kit.build())),
        ("__PANELS__", json.dumps(facts, separators=(",", ":"), ensure_ascii=True)),
    ):
        need(template.count(tag) == 1 and "</script" not in body.lower())
        template = template.replace(tag, body)
    for tag in ("style", "script"):
        need(template.count(f"<{tag}>") == 1)
        text = template.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        template = template.replace("__" + tag.upper() + "__", feed.digest(text))
    return template.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    body = render()
    need(PAGE.resolve() == PAGE)
    if args.write:
        PAGE.write_bytes(body)
    need(PAGE.read_bytes() == body)
    print(PAGE.name, len(body))
