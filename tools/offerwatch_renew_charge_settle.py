"""Experimental local cart comparison for an existing OfferWatch saving watch."""

import argparse
import json
import os
import runpy
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_choice as watch
    from .offerwatch_renew_charge import permitted
else:
    here = Path(__file__).resolve()
    portable = here.name == "settle.py"
    watch = SimpleNamespace(
        **runpy.run_path(
            str(
                here.with_name("watch.py" if portable else "offerwatch_renew_choice.py")
            )
        )
    )
    permitted = runpy.run_path(
        str(here.with_name("charge.py" if portable else "offerwatch_renew_charge.py"))
    )["permitted"]


def decide(state, q, now, allow):
    """Use the original token, stock and receipt time checks. Only a matched quote spends the token."""
    k = q.get("sku") if isinstance(q, dict) else None
    watch.need(watch.label(k))
    pref = state["watches"].get(k)
    token = pref and pref["token"]
    out = watch.confirm(state, q, now)
    if out["confirmed"] or not (
        allow is True
        and token
        and pref["token"] is None
        and q["available"]
        and pref["goal"] == "save"
    ):
        return out
    old = watch.prices(state["row"])[k]["price"]
    if not permitted(
        pref["start"], pref["cap"], pref["minimum"], old, q["total"], "recheck"
    ):
        return out
    del state["watches"][k]
    return {
        "confirmed": True,
        "sku": k,
        "price": q["total"],
        "observed_ms": q["observed_ms"],
        "revised": True,
    }


def settle(db, quote, until_ms, *, allow=False, margin_ms=0, now=None):
    watch.need(
        watch.num(until_ms, watch.MAX)
        and type(margin_ms) is int
        and margin_ms >= 0
        and type(allow) is bool
    )
    path = Path(db).absolute()
    watch.need(path.is_file() and not path.is_symlink())
    info = path.stat()
    watch.need(info.st_nlink == 1)
    if os.name == "posix":
        watch.need(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as c, c:
        c.execute("PRAGMA trusted_schema=OFF")
        c.execute("BEGIN IMMEDIATE")
        (raw,) = c.execute("SELECT body FROM watch WHERE id=1").fetchone()
        state = json.loads(raw)
        instant = watch.clock(now)
        if instant + margin_ms >= until_ms or instant < state["clock"]:
            return {"confirmed": False}
        answer = decide(state, quote, instant, allow)
        state["clock"] = instant
        c.execute("UPDATE watch SET body=? WHERE id=1", (json.dumps(state),))
        return answer


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("db")
    p.add_argument("quote")
    p.add_argument("--until-ms", type=int, required=True)
    p.add_argument("--accept-revised", action="store_true")
    args = p.parse_args()
    try:
        print(
            json.dumps(
                settle(
                    args.db,
                    watch.read(args.quote),
                    args.until_ms,
                    allow=args.accept_revised,
                )
            )
        )
    except (ValueError, TypeError, OSError, RecursionError, sqlite3.Error):
        p.error("기기 전용 구독, 검산 파일, 마감 시각과 입력 형식을 확인하세요.")


if __name__ == "__main__":
    main()
