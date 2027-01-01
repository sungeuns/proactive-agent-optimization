"""Full quantity snapshots for a private two-option watch. Offline pilot only."""

import json
import runpy
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_lotbell as lot
else:
    path = Path(__file__)
    name = "lot.py" if path.name == "sync.py" else "offerwatch_renew_lotbell.py"
    lot = SimpleNamespace(**runpy.run_path(str(path.with_name(name))))

FORMAT = "OfferWatch-LotSync-1"
LIMIT = 2**53 - 1
MAX_AGE = 3000
fields, check, number = lot.exact_fields, lot.check, lot.number


def scope(shop, skus):
    check(type(shop) is str and lot.base.SKU.fullmatch(shop))
    return shop, lot.base.skus(skus).copy()


def validate(frame, shop, skus):
    fields(frame, {"format", "shop", "seq", "observed", "menu"})
    check(frame["format"] == FORMAT and frame["shop"] == shop)
    number(frame["seq"], 1, LIMIT)
    number(frame["observed"], 0, LIMIT - MAX_AGE)
    lot.choose(frame["menu"], skus, 1, 1, 0, 1)


class Publisher:
    """One ordered writer per shop and pair. Persist last before publishing."""

    def __init__(self, shop, skus, last=None):
        self.shop, self.skus = scope(shop, skus)
        if last is not None:
            validate(last, self.shop, self.skus)
        self.last = deepcopy(last)

    def publish(self, local, observed):
        menu = lot.publish(local, self.skus)
        previous = self.last
        changed = previous is None or menu != previous["menu"]
        if previous is not None:
            check(observed > previous["observed"])
        seq = 1 if previous is None else previous["seq"] + int(changed)
        frame = {
            "format": FORMAT,
            "shop": self.shop,
            "seq": seq,
            "observed": observed,
            "menu": menu,
        }
        validate(frame, self.shop, self.skus)
        self.last = deepcopy(frame)
        return frame, changed


class Watch:
    """A single authorized watch. No customer parameters go to the publisher."""

    def __init__(self, shop, skus, a, b, fee, cap):
        self.shop, self.skus = scope(shop, skus)
        self.params = (
            number(a, 1, 2),
            number(b, 1, 2),
            number(fee, 0, lot.base.MAX),
            number(cap, 1, lot.base.MAX * 5),
        )
        self.last = None
        self.now = -1
        self.active = True
        self.fault = False
        self.verdict = "review"
        self.visible = False
        self.known = None

    def step(self, now, frame=None, *, cancel=False):
        number(now, 0, LIMIT)
        check(
            now >= self.now and type(cancel) is bool and (not cancel or frame is None)
        )
        if frame is not None:
            validate(frame, self.shop, self.skus)
            check(frame["observed"] <= now)
        self.now = now
        gap = 0
        why = "tick"
        old = self.last
        if cancel:
            self.active = False
        if not self.active:
            why = "cancelled"
        elif frame is not None:
            seq, at = frame["seq"], frame["observed"]
            if old and seq < old["seq"]:
                why = "older"
            elif old and (
                (seq == old["seq"] and old["menu"] != frame["menu"])
                or (seq > old["seq"] and at <= old["observed"])
            ):
                self.fault = True
                why = "conflict"
            elif old and seq == old["seq"] and (at <= old["observed"] or self.fault):
                why = "duplicate" if at == old["observed"] else "ignored"
            else:
                gap = max(0, seq - old["seq"] - 1) if old else 0
                self.last = deepcopy(frame)
                self.fault = False
                why = "refresh" if old and old["seq"] == seq else "new"
        valid = (
            self.active
            and not self.fault
            and self.last is not None
            and now - self.last["observed"] < MAX_AGE
        )
        choice = lot.choose(self.last["menu"], self.skus, *self.params) if valid else {}
        self.verdict = choice.get("verdict", "review")
        action = "hold"
        if self.verdict != "possible":
            if self.visible:
                action = "withdraw"
                self.visible = False
        elif not self.visible and self.known in ("short", "over"):
            action = "display"
            self.visible = True
        if self.verdict != "review":
            self.known = self.verdict
        return {
            "seq": self.last["seq"] if self.last else None,
            "gap": gap,
            "source": why,
            "action": action,
            "verdict": self.verdict,
            "visible": self.visible,
            "total": choice.get("total") if self.verdict == "possible" else None,
        }


def stream(args, reader):
    op, shop, q, s, *rest = args
    if op == "publish":
        check(not rest)
        publisher = Publisher(shop, [q, s])
    else:
        check(op == "follow" and len(rest) == 4)
        watch = Watch(shop, [q, s], *map(lot.base.decimal, rest))
    while raw := reader.readline(lot.base.LIMIT + 1):
        row = lot.base.parse(raw)
        if op == "publish":
            fields(row, {"local", "observed"})
            yield publisher.publish(row["local"], row["observed"])[0]
        else:
            fields(row, {"now", "frame", "cancel"})
            yield watch.step(row["now"], row["frame"], cancel=row["cancel"])


if __name__ == "__main__":
    try:
        for out in stream(sys.argv[1:], sys.stdin.buffer):
            print(json.dumps(out, separators=(",", ":")), flush=True)
    except (ValueError, TypeError, OSError, OverflowError, RecursionError):
        sys.exit("입력 형식, 매장, 상품, 수량 또는 시간 오류로 중지했습니다.")
