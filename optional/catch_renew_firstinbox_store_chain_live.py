"""Select before opening any retained guest session. Controls use other sessions."""

import json
import socket
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstinbox_store_live as live

original = live.series


def selective(ask, zone):
    board = None
    compare = False
    stale = set()

    def terms(read, slot):
        minimum, fare, amount, expiry = read["terms"]
        value = read["prices"][slot % 10]
        coupon = amount if slot >= 10 and read["at"] <= expiry else 0
        return coupon, fare if value - coupon < minimum else 0

    def dispatch(role, **kwargs):
        nonlocal board, compare
        op = kwargs.get("op")
        if op == "return":
            slot = kwargs["slot"]
            coupon, fare = terms(board, slot)
            if slot not in stale or fare > coupon:
                return None
            row = ask(role, **kwargs)
            if not row[-1][-1][-1]:
                stale.remove(slot)
            return row
        row = ask(role, **kwargs)
        if op == "read":
            if not compare:
                if board:
                    stale.update(
                        i for i in range(20) if terms(board, i) != terms(row, i)
                    )
                board = row
            compare = not compare
        return row

    return original(dispatch, zone)


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use the isolated lab")
    with patch.object(live, "series", selective):
        print(
            json.dumps(
                [live.measure(z) for z in ("UTC", "Asia/Seoul")], separators=(",", ":")
            )
        )
