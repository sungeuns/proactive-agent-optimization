"""Offline public updates over a fixed option roster, with full-snapshot recovery."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from .basket_choice import money, unique
from .variants import (
    LIMIT,
    candidates,
    raw,
    read,
    request,
    require,
    stamp,
    validate,
)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def tag(doc):
    # Digest of public contents only. It cannot establish the identity of the publisher.
    return hashlib.sha256(packed(validate(doc)).encode("ascii")).hexdigest()


def build(history):
    require(type(history) is list and 2 <= len(history) <= 65)
    prev = validate(history[0])
    require(prev["terms"] is not None)
    latest = {}
    for doc in history[1:]:
        validate(doc)
        require(
            doc["group"] == prev["group"]
            and doc["revision"] == prev["revision"] + 1
            and doc["terms"] is not None
        )
        require(len(doc["items"]) == len(prev["items"]))
        for old, new in zip(prev["items"], doc["items"], strict=True):
            require((old["sku"], old["size"]) == (new["sku"], new["size"]))
            if old != new:
                latest[new["sku"]] = dict(new)
        prev = doc
    return {
        "group": prev["group"],
        "from": history[0]["revision"],
        "revision": prev["revision"],
        "until": prev["until"],
        "terms": prev["terms"].copy(),
        "edits": list(latest.values()),
        "check": tag(prev),
    }


def check(event):
    require(
        type(event) is dict
        and event.keys()
        == {"group", "from", "revision", "until", "terms", "edits", "check"}
    )

    require(
        type(event["check"]) is str and re.fullmatch("[0-9a-f]{64}", event["check"])
    )
    require(1 <= money(event["revision"], 1) - money(event["from"], 1) <= 64)
    require(type(event["edits"]) is list and event["terms"] is not None)
    rows = event["edits"] or [
        {"sku": "TEMP", "size": "TEMP", "stock": False, "price": 1}
    ]
    validate(
        {k: event[k] for k in ("group", "revision", "until", "terms")} | {"items": rows}
    )
    return event


def encode(event):
    return "<p>" + packed(check(event)) + "</p>"


def decode(body):
    require(
        type(body) is str
        and body.isascii()
        and 0 < len(body) <= LIMIT
        and body.startswith("<p>")
        and body.endswith("</p>")
    )
    event = json.loads(body[3:-4], object_pairs_hook=unique)
    require(encode(event) == body)
    return event


def resolve(previous, event, reload=None):
    check(event)
    if previous is not None:
        validate(previous)
        require(previous["group"] == event["group"])
        if previous["revision"] > event["revision"]:
            return "behind", previous
        if previous["revision"] == event["revision"]:
            require(tag(previous) == event["check"])
            return "repeat", previous
        if previous["revision"] >= event["from"]:
            edits = {r["sku"]: r for r in event["edits"]}
            options = {v["sku"]: v["size"] for v in previous["items"]}
            if all(options.get(k) == v["size"] for k, v in edits.items()):
                updated = {k: event[k] for k in ("group", "revision", "terms", "until")}
                updated["items"] = [edits.get(v["sku"], v) for v in previous["items"]]
                if tag(updated) == event["check"]:
                    return "merged", updated
    if reload is None:
        return "need_snapshot", None
    current = validate(reload())
    require(current["group"] == event["group"] and current["terms"] is not None)
    if current["revision"] < event["revision"]:
        return "lagging", None
    require(current["revision"] != event["revision"] or tag(current) == event["check"])
    return "recovered", current


def plan(local, previous, event, at, reload=None, *, verify=False):
    request(local)
    require(check(event)["group"] == local["group"])
    now = stamp(at)
    if now >= min(stamp(local["expires"]), stamp(event["until"])):
        return {"status": "expired", "checks": []}
    require(type(verify) is bool)
    if verify:
        require(reload is not None)
        if previous is not None:
            require(validate(previous)["group"] == event["group"])
        state, doc = resolve(None, event, reload)
        if doc is not None and previous is not None:
            if doc["revision"] < previous["revision"]:
                return {"status": "lagging", "checks": []}
            if doc["revision"] == previous["revision"]:
                require(doc == previous)
                return {"status": "repeat", "checks": []}
        if doc is not None:
            state = "verified"
    else:
        state, doc = resolve(previous, event, reload)
    result = {"status": state, "checks": []}
    if state not in ("merged", "recovered", "verified"):
        return result
    if now >= stamp(doc["until"]):
        return {"status": "expired", "checks": []}
    return result | {"revision": doc["revision"], "checks": candidates(local, doc)}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    publish = sub.add_parser("publish")
    publish.add_argument("history", type=Path)
    agent = sub.add_parser("plan")
    for k in ("local", "previous", "event"):
        agent.add_argument(k, type=Path)
    paths = agent.add_mutually_exclusive_group()
    paths.add_argument(
        "--recover-with",
        type=Path,
        help="Use only if the public baseline cannot be updated",
    )
    paths.add_argument(
        "--verify-with",
        type=Path,
        help="Always compare this complete snapshot before planning",
    )
    agent.add_argument("--at", required=True)
    args = cli.parse_args()
    try:
        if args.action == "publish":
            print(encode(build(read(args.history))))
        else:
            event = decode(raw(args.event).removesuffix("\n").removesuffix("\r"))
            source = args.verify_with or args.recover_with
            current = (lambda: read(source)) if source else None
            print(
                packed(
                    plan(
                        read(args.local),
                        read(args.previous),
                        event,
                        args.at,
                        current,
                        verify=args.verify_with is not None,
                    )
                )
            )
    except (ValueError, OSError, RecursionError):
        cli.error(
            "Check the fixed public roster, approval, issue order and fixture contents."
        )


if __name__ == "__main__":
    main()
