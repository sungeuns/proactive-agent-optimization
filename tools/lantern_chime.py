"""One seller-authorised check instant. No remote calendars, alarms or prices."""

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from .lantern_forecast import FORM, KST, need, number, valid_sku

UTC = timezone.utc
ICAL = "%Y%m%dT%H%M%SZ"
PRODID = "-//OfferWatch//Chime 1//EN"


def moment(ms):
    need(946684800000 <= number(ms) < 4133980800000 and ms % 1000 == 0)
    return datetime.fromtimestamp(ms // 1000, UTC)


def parse_stamp(value, fmt, tz):
    dt = datetime.strptime(value, fmt).replace(tzinfo=tz)
    return int(dt.timestamp()) * 1000


@dataclass(frozen=True)
class Notice:
    """One SKU and one campaign per trusted binding. Use a fresh UID per campaign."""

    uid: str
    seq: int
    stamp: int
    check: int
    cancelled: bool = False

    def __post_init__(self):
        need(type(self.uid) is str and len(self.uid) <= 64)
        local, sep, server = self.uid.partition("@")
        valid_sku(local)
        need(sep and re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)+", server))
        need(number(self.seq) <= 2147483647 and type(self.cancelled) is bool)
        moment(self.stamp)
        moment(self.check)

    def render(self, fmt, *, approved):
        need(approved is True and fmt in ("ical", "html"))
        if fmt == "html":

            def local(t):
                return moment(t).astimezone(KST).strftime(FORM)

            state = "취소" if self.cancelled else "예정"
            return (
                f"<p>일정 {self.uid} · 제{self.seq}판 · 한국 시각 · 수정 {local(self.stamp)} · "
                f"가격 확인 {local(self.check)} · {state}</p>"
            ).encode()
        state = "CANCELLED" if self.cancelled else "CONFIRMED"
        return (
            "\r\n".join(
                (
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:" + PRODID,
                    "BEGIN:VEVENT",
                    "UID:" + self.uid,
                    "SEQUENCE:" + str(self.seq),
                    "DTSTAMP:" + moment(self.stamp).strftime(ICAL),
                    "DTSTART:" + moment(self.check).strftime(ICAL),
                    "STATUS:" + state,
                    "SUMMARY:Check price",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                )
            )
        ).encode("ascii")


def parse(raw, uid, fmt="ical"):
    """A strict profile reader for the example only. Reject any additional fields."""
    need(type(raw) is bytes and 0 < len(raw) <= 512 and fmt in ("ical", "html"))
    if fmt == "ical":
        lines = raw.decode("ascii").split("\r\n")
        need(len(lines) == 13)
        _, seq, stamp, check, state = [s.partition(":")[2] for s in lines[4:9]]
        data = Notice(
            uid,
            int(seq),
            parse_stamp(stamp, ICAL, UTC),
            parse_stamp(check, ICAL, UTC),
            state == "CANCELLED",
        )
    else:
        lines = raw.decode().split(" · ")
        need(len(lines) == 6)
        data = Notice(
            uid,
            int(lines[1][1:-1]),
            parse_stamp(lines[3][3:], FORM, KST),
            parse_stamp(lines[4][6:], FORM, KST),
            lines[5] == "취소</p>",
        )
    need(data.render(fmt, approved=True) == raw)
    return data


def replace(old, new, *, now, allowed, latest=True):
    """The host must authenticate the binding. Conflicting equal versions stop processing."""
    need(allowed is True and type(new) is Notice and number(now) >= new.stamp)
    if old is None:
        return new
    need(type(old) is Notice and new.uid == old.uid)
    if new.seq == old.seq:
        need(new == old)
    if latest is True and new.seq <= old.seq:
        return old
    need(latest is False or (latest is True and new.stamp >= old.stamp))
    return new


def due(notice, now, until, *, allowed, delay=500, backup=None):
    """Only move a public read. A private check and display require separate permission."""
    need(type(notice) is Notice and number(now) >= notice.stamp)
    if allowed is not True or notice.cancelled or now >= number(until):
        return None
    target = max(now, number(notice.check + number(delay)))
    if backup is not None:
        target = max(now, min(target, number(backup)))
    return target if target < until else None
