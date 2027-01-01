"""Read a public shipping review time from a controlled, local WPC test email."""

import re
from datetime import datetime
from email import policy
from email.parser import BytesParser

from optional.native_trials import now
from pao.core import require

from .inbox_transport import Body, fetch, ids, select
from .receipt_trial import wait

STAMP = r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ"
PREFIX = "SKU UTC | Check shipping at "


def parse(raw, index, typed):
    # No fetches or HTML execution. This fixture is local and not sender authentication.
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    require(
        not msg.defects
        and not msg.is_multipart()
        and msg.get_content_type() == "text/html"
    )
    require(msg.get_content_charset() == "utf-8")
    for k, v in [
        ("To", f"buyer{index}@example.invalid"),
        ("From", "Offline lab <owner@example.invalid>"),
        ("Subject", "Price drop alert for Example UTC"),
    ]:
        require(msg.get_all(k, []) == [v])
    html = msg.get_content()
    p = Body()
    p.feed(html)
    p.close()
    text = " ".join(" ".join(p.parts).split())
    require(not p.blocks and p.hidden is None and "Example UTC 100,000" in text)
    require(re.findall(r"([0-9,]+)\s*₩", text) == ["100,000"])
    require(text.count(PREFIX) == 1)
    stamps = re.findall(re.escape(PREFIX) + f"({STAMP})(?= |$)", text, flags=re.ASCII)
    require(len(stamps) == 1)
    value = stamps[0]
    if typed:
        tags = re.findall(r'<time datetime="(' + STAMP + r')">', html, flags=re.ASCII)
        require(tags == stamps)
        value = tags[0]
    element = f'<time datetime="{value}">{value}</time>' if typed else value
    require(html.count("<time") == int(typed) and f"<p>{PREFIX}{element}</p>" in html)
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def listen(box, index, prior, typed, zero):
    epoch, last = prior
    wait(zero, -900)
    start = now() - zero
    with box.connect(index) as m:
        _, valid = select(m)
        require(valid == epoch)
        new = ids(m, last)
        ready = now() - zero
        require(not new and ready < 0)
        signal = None
        while not new and now() - zero < 9750:
            with m.idle(duration=max(0.01, (zero + 9750 - now()) / 1000)) as stream:
                for tag, _ in stream:
                    if tag == "EXISTS":
                        signal = now() - zero
                        break
                else:
                    break
            new = ids(m, last)
        result = {
            "connect": start,
            "ready": ready,
            "exists": signal,
            "read": None,
            "hint": None,
        }
        if new:
            (uid,) = new
            raw = fetch(m, uid)
            hint = parse(raw, index, typed) * 1000 - zero
            result.update(read=now() - zero, hint=hint, bytes=len(raw))
        return result
