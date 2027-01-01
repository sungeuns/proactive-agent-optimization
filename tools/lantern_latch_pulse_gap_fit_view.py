"""Print a self-contained, script-free Korean report from local aggregate counts."""

import base64
import hashlib
from html import escape
from importlib.resources import files
from string import Template

from . import lantern_latch_pulse_gap_fit as fit

NAMES = {
    "hourly": "매시간 조회",
    "three": "3시간마다 조회",
    "m0": "즉시 발행",
    "m15": "15분 모아 발행",
    "m60": "60분 모아 발행",
    "m120": "120분 모아 발행",
}
WHY = {
    "timing": "매시간 조회가 3시간 안에 찾은 기회의 95%를 지키지 못했습니다.",
    "empty": "매시간 조회가 제때 찾은 기회가 없어 비교를 보류합니다.",
    "volume": "발행과 조회를 합한 건수가 3시간 간격의 조회 수 이상입니다.",
    "missed": "가격이 다시 오르기 전까지 놓친 기회가 매시간 조회보다 많습니다.",
    "pilot": "매시간 조회와 공통인 제때 발견 비율이 95% 이상이고 종료까지 놓친 수가 늘지 않았습니다. 총 건수도 3시간 간격의 조회보다 적습니다.",
}


def metrics(summary):
    values = summary["arms"]
    hourly, batch = values["hourly"], values["m60"]
    n = hourly["within3h"]
    pair = batch["paired_hourly"]
    if n:
        fraction = f"{pair:,} / {n:,}"
        if not pair:
            label = f"매시간 조회가 제때 찾은 {n:,}건을 60분 묶음은 모두 놓치거나 늦게 찾았습니다."
        else:
            label = f"매시간 조회가 제때 찾은 {n:,}건 중 {pair:,}건을 60분 묶음도 제때 찾았습니다."
    else:
        fraction = "비교 보류"
        label = "매시간 조회로 3시간 안에 찾은 기회가 없습니다."
    return fraction, label


def table(summary):
    rows = []
    for key, label in NAMES.items():
        a = summary["arms"][key]
        compared = (
            f"{a['paired_hourly']:,} / {summary['arms']['hourly']['within3h']:,}"
            if summary["arms"]["hourly"]["within3h"]
            else "—"
        )
        values = [
            ("제때 발견", f"{a['within3h']:,}"),
            ("늦게 발견", f"{a['late']:,}"),
            ("놓침", f"{a['missed']:,}"),
            ("매시와 공통", compared),
            ("발행", f"{a['sent']:,}"),
            ("조회", f"{a['requests']:,}"),
            ("합계", f"{a['operations']:,}"),
        ]
        cells = "".join(f'<td data-title="{k}">{v}</td>' for k, v in values)
        rows.append(f'<tr class="{key}"><th scope="row">{label}</th>{cells}</tr>')
    return (
        '<table><thead><tr><th scope="col">방식</th>'
        + "".join(f'<th scope="col">{k}</th>' for k, _ in values)
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )


def render(doc, *, sample):
    prior, current = doc["training"], doc["evaluation"]
    fraction, text = metrics(current)
    arms = current["arms"]
    hour, three, packet = arms["hourly"], arms["three"], arms["m60"]
    rows = []
    high = max(a["operations"] for a in (hour, three, packet))
    for k in ("hourly", "three", "m60"):
        a = arms[k]
        count = a["operations"]
        rows.append(
            f'<div class="bar {k}"><span>{NAMES[k]}</span><progress aria-label="{NAMES[k]} 처리 건수" max="{high}" value="{count}"></progress><b>{count:,}건</b></div>'
        )
    lost = hour["within3h"] - packet["paired_hourly"]
    gained = packet["within3h"] - packet["paired_hourly"]
    title = (
        "60분 묶음 수신을 시험합니다"
        if doc["reason"] == "pilot"
        else "매시간 조회를 유지합니다"
    )
    content = Template(
        files("tools")
        .joinpath("lantern_latch_pulse_gap_fit.html")
        .read_text(encoding="utf-8")
    )
    note = (
        "예시 기록입니다. 처음 4주는 오전 8시부터 한 시간만 가격이 내립니다. 정확히 9시에 원래 가격으로 돌아와 60분을 기다리면 늦습니다."
        if sample
        else "입력한 가격 기록의 집계입니다. 상품명과 한도는 싣지 않았습니다. 관심 활동이 드러날 수 있으니 기기 안에 보관하세요."
    )
    option = doc["option"]
    result = current["arms"][option]
    if not prior["arms"]["hourly"]["within3h"]:
        alternate = (
            "첫 4주에 비교할 기회가 없었습니다. 아래 3시간 간격 결과는 비교용입니다."
        )
    elif option == "hourly":
        alternate = (
            "앞선 4주 기준으로는 다른 발행 간격도 세 조건을 모두 통과하지 못했습니다."
        )
    else:
        alternate = f"매장이 발행 간격을 바꿀 수 있다면 첫 4주로 고른 실험 후보는 ‘{NAMES[option]}’입니다."
    fit.need(doc["observed_reason"] == fit.reason(current))
    markup = content.substitute(
        tag="예시 기록" if sample else "내 기록",
        note=note,
        limit=doc["limit"],
        delay=f"{doc['delay_seconds']:,}",
        title=title,
        alternate=alternate,
        choice=NAMES[option],
        alt_operations=f"{result['operations']:,}",
        alt_on_time=f"{result['within3h']:,}",
        alt_pair=f"{result['paired_hourly']:,}",
        alt_missed=f"{result['missed']:,}",
        reason=WHY[doc["reason"]],
        observed=WHY[doc["observed_reason"]],
        previous=metrics(prior)[1],
        prior=table(prior),
        test=table(current),
        prior_total=f"{prior['episodes']:,}",
        signals=f"{current['signals']:,}",
        episodes=f"{current['episodes']:,}",
        fraction=escape(fraction),
        message=escape(text),
        lost=f"{lost:,}",
        gained=f"{gained:,}",
        bars="".join(rows),
        sent=f"{packet['sent']:,}",
        requests=f"{packet['requests']:,}",
        skipped=f"{packet['skipped']:,}",
        missed=f"{packet['missed']:,}",
        late=f"{packet['late']:,}",
        paired_three=f"{packet['paired_three']:,}",
        three=f"{three['within3h']:,}",
    )
    style = markup.split("<style>", 1)[1].split("</style>", 1)[0]
    token = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode("ascii")
    return markup.replace("__STYLE__", token).rstrip().encode()
