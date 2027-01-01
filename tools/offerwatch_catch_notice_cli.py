"""Local/offline extension to CheckEnd. The host owns all consent and freshness checks."""

import json
import sys
import zipfile

from tools import offerwatch_catch_batch_cli as original
from tools import offerwatch_catch_notice as notice
from tools import offerwatch_catch_notice_changes as changes

catalog, w, need = notice.catalog, notice.w, notice.need
LIMIT = 768 * 1024


def read(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    data = json.loads(
        raw.decode(),
        object_pairs_hook=catalog.unique,
        parse_constant=catalog.reject,
        parse_float=catalog.reject,
    )
    need(type(data) is dict)
    return data


def execute(args, source):
    if args in (["demo"], ["example"]):
        with zipfile.ZipFile(sys.argv[0]) as z:
            data = read(z.read("notice.json"))
        if args == ["example"]:
            return data
        checks = notice.review(**data)
        return {
            "simulation": True,
            "checks": {s: v["status"] for s, v in checks.items()},
            "sent": 0,
            "orders": 0,
        }
    need(len(args) == 1 and args[0] in ("path", "inspect", "review", "publish", "plan"))
    data = read(source.read(LIMIT + 1))
    if args == ["path"]:
        w.fields(data, "approved")
        return {"path": notice.path(data["approved"])}
    if args == ["inspect"]:
        w.fields(data, "approved", "products")
        return notice.snapshot(data["approved"], w.encode(data["products"]).encode())
    return {"review": notice.review, "publish": changes.publish, "plan": changes.plan}[
        args[0]
    ](**data)


def main():
    if sys.argv[1:2] != ["notice"]:
        return original.main()
    try:
        print(w.encode(execute(sys.argv[2:], sys.stdin.buffer)))
        return 0
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
        OSError,
        zipfile.BadZipFile,
    ):
        print(w.encode({"status": "hold"}))
        return 2
