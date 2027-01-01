"""Isolated paired announcement reader. No access to the hidden sale times."""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

from tools.sale_times import parse_time, unique

from .fresh_buyer import KEYS, emit
from .reader import SKU
from .updates_reader import follow
from .zone_reader import sessions


class Announcement(HTMLParser):
    """Only the known one-item lab renderings are in scope."""

    def __init__(self):
        super().__init__()
        self.script = False
        self.blocks = []
        self.stamps = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.script = True
            self.blocks.append("")
        if tag == "time":
            self.stamps.append(dict(attrs).get("datetime"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = False

    def handle_data(self, data):
        if self.script:
            self.blocks[-1] += data
        else:
            self.text.append(data)


def parse(raw, broad=False):
    doc = Announcement()
    doc.feed(raw)
    doc.close()
    text = "".join(doc.text)
    hints = set()
    for block in doc.blocks:
        obj = json.loads(block, object_pairs_hook=unique)
        if obj.get("sku") != SKU:
            continue
        offers = [obj] if obj.get("@type") == "Offer" else obj.get("offers", [])
        for offer in offers:
            if (
                offer.get("@type") == "Offer"
                and offer.get("sku", SKU) == SKU
                and "validFrom" in offer
            ):
                hints.add(parse_time(offer["validFrom"]))
    prefix = SKU + " 할인 시작 예정 · "
    if prefix in text:
        tail = text.split(prefix, 1)[1]
        hints.update(parse_time(x) for x in doc.stamps)
        if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC", tail):
            hints.add(
                datetime.strptime(tail, "%Y-%m-%d %H:%M:%S UTC").replace(
                    tzinfo=timezone.utc
                )
            )
        elif broad:
            local = datetime.strptime(
                tail, "%Y년 %m월 %d일 %H시 %M분 %S초 (한국 시각)"
            ).replace(tzinfo=timezone(timedelta(hours=9)))
            hints.add(local)
    if len(hints) != 1:
        return None
    return int(hints.pop().timestamp())


def plan(key, raw, origin):
    if key == "h":
        return []
    if key == "g":
        obj = json.loads(raw, object_pairs_hook=unique)
        when = (
            int(parse_time(obj["validFrom"]).timestamp())
            if obj.get("sku") == SKU
            else None
        )
    else:
        when = parse(raw, key == "f")
    if when is None or when < origin:
        return [2550, 8550]
    return [(when - origin) * 1000 + t for t in (550, 2550)]


def prepare(folder):
    source = json.loads(input())
    root = source["origin"]
    schedule = {}
    for k in dict(sessions(folder)):
        schedule[k] = plan(k, source["pages"][k], root)
        (folder / k / "lookups.json").write_text(
            json.dumps({"origin": root, "times": schedule[k]})
        )
    emit(schedule)


if __name__ == "__main__":
    home = Path(sys.argv[1])
    if len(sys.argv) > 2:
        prepare(home)
    else:
        schedule = {
            k: json.loads((home / k / "lookups.json").read_bytes()) for k in KEYS
        }
        emit(schedule)
        follow(home)
