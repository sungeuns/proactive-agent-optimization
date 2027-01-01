"""One policy per request across all readers of the disposable two-variation shop."""

import json
from hashlib import sha256
from unittest.mock import patch

from . import catch_renew_twinbell_store as twin

ROOT, need, now = twin.ROOT, twin.need, twin.now
APP = "optional/catch_renew_rulebell_store.php"
POLICY = "tools/offerwatch_renew_rulebell_policy.php"
EXTRACT = "tools/offerwatch_renew_rulebell_woo.php"
RULES = ("two", "q1", "s1", "sum3", "unknown")
prepare_twin, parse_twin = twin.prepare, twin.parse
serve_twin, request_twin, read_twin = twin.serve, twin.request, twin.read


def sources():
    return twin.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (APP, POLICY, EXTRACT, "optional/catch_renew_rulebell_store.py")
    }


def command(reverse: bool):
    cmd = twin.command(reverse)
    old = "optional.catch_renew_twinbell_store"
    need(cmd[2].count(old) == 1, "Unexpected lab wrapper")
    cmd[2] = cmd[2].replace(old, "optional.catch_renew_rulebell_store")
    return cmd


def prepare(home):
    prepare_twin(home)
    path = home / "quiet.php"
    src = path.read_text()
    app = (ROOT / APP).read_text().removeprefix("<?php")
    marker = "function tb_seller(array $ids): array {"
    for old, new in (
        (marker, app + "\n" + marker),
        (
            "if ($mode==='tb_seller') require_once '/lab/" + twin.EXTRACT + "';",
            "if ($mode!=='tb_write') require_once '/lab/" + POLICY + "';",
        ),
        (
            "$value=match ($mode) {",
            "if ($mode!=='tb_write') rb_apply($args);\n        $value=match ($mode) {",
        ),
        ("'tb_seller'=>tb_seller($ids)", "'tb_seller'=>rb_seller($ids)"),
        ("'tb_cart'=>tb_cart($ids,$args)", "'tb_cart'=>rb_cart($ids,$args)"),
    ):
        need(src.count(old) == 1, "Unexpected disposable fixture")
        src = src.replace(old, new)
    path.write_text(src)


def parse(raw):
    fields = json.loads(raw.decode("ascii"), object_pairs_hook=twin.unique)
    need(type(fields) is dict and fields.get("rule") in RULES, "Invalid merchant rule")
    rule = fields.pop("rule")
    return {**parse_twin(json.dumps(fields).encode()), "rule": rule}


def seller(raw):
    need(type(raw) is str and 0 < len(raw) <= 1024, "Invalid merchant output")
    row = json.loads(raw, object_pairs_hook=twin.unique)
    need(
        type(row) is dict
        and set(row) == {"skus", "units", "allowed"}
        and row["skus"] == list(twin.SKUS),
        "Invalid merchant fields",
    )
    prices, allowed = row["units"], row["allowed"]
    if allowed is None:
        need(prices == [None, None], "Unknown rule must suppress prices")
    else:
        need(
            type(prices) is list
            and len(prices) == 2
            and all(type(v) is int and 1 <= v <= 30000000 for v in prices),
            "Invalid unit prices",
        )
        need(
            type(allowed) is list
            and all(v in ("11", "12", "21", "22") for v in allowed)
            and len(allowed) == len(set(allowed)),
            "Invalid allowed quantities",
        )
    return raw


def serve(ask, env, reverse):
    settings = None

    def begin(raw):
        # TwinBell joins all readers and carts before requesting another line.
        nonlocal settings
        args = parse(raw)
        settings = {"rule": args.pop("rule"), "unit": args["unit"]}
        return args

    def request(worker, data):
        need(settings is not None, "Missing rule")
        return request_twin(worker, {**data, **settings})

    def read(worker, mode):
        if mode != "seller":
            return read_twin(worker, mode)
        value, start, end = request(worker, {})
        return {"seller": seller(value), "sellerStart": start, "sellerEnd": end}

    with (
        patch.object(twin, "parse", begin),
        patch.object(twin, "request", request),
        patch.object(twin, "read", read),
    ):
        serve_twin(ask, env, reverse)


def main():
    with patch.object(twin, "prepare", prepare), patch.object(twin, "serve", serve):
        twin.main()


if __name__ == "__main__":
    main()
