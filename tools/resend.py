"""Offline exercise for resuming one seller campaign after a quiet period."""

import argparse
import json
import re
from pathlib import Path

from . import perks
from .shipping_update import public_code

HEADER = re.compile(r"<p>Campaign ([A-Z0-9-]+) [|] Revision ([1-9][0-9]{0,8})</p>")


def require(test):
    if not test:
        raise ValueError("Review campaign, revision and approval")


def render(campaign, revision, doc, typed=False):
    public_code(campaign)
    require(type(revision) is int and 1 <= revision <= 999999999)
    return f"<p>Campaign {campaign} | Revision {revision}</p>\n" + perks.render(
        doc, typed
    )


def parse(body, typed=None):
    require(type(body) is str and body.isascii() and len(body) <= perks.LIMIT)
    head, _, content = body.partition("\n")
    header = HEADER.fullmatch(head)
    require(header)
    public_code(header[1])
    if typed is None:
        typed = perks.BLOCK in content
    return (header[1], int(header[2]), perks.parse(content, typed))


def choose(messages):
    require(1 <= len(messages) <= 64)
    seen = {}
    root = None
    for campaign, revision, doc in messages:
        group = (campaign, doc["sku"])
        if root is None:
            root = group
        require(group == root)
        require(seen.setdefault(revision, doc) == doc)
    return root[0], max(seen), seen[max(seen)]


def tag(record):
    return f'"{record[0]}:{record[1]}"'


def plan(local, now, messages):
    require(
        type(local) is dict
        and local.keys() == {"campaign", "approval", "resume", "revoked"}
    )
    public_code(local["campaign"])
    require(type(local["revoked"]) is bool)
    perks.consent(local["approval"])
    t = perks.stamp(now)
    start = perks.stamp(local["resume"])
    if local["revoked"] or t < start or t >= perks.stamp(local["approval"]["expires"]):
        return {
            "status": "revoked"
            if local["revoked"]
            else "quiet"
            if t < start
            else "expired",
            "candidates": [],
        }
    campaign, revision, doc = choose(messages)
    require(campaign == local["campaign"])
    return {"revision": revision, **perks.rank(doc, local["approval"], now)}


def read_notice(path):
    return parse(perks.raw(path).replace("\r\n", "\n").removesuffix("\n"))


def revise(previous, seller, typed=False):
    campaign, version, doc = previous
    perks.validate(seller)
    require(seller["sku"] == doc["sku"] and seller["until"] == doc["until"])
    return render(campaign, version + int(seller != doc), seller, typed)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="cmd", required=True)
    make = sub.add_parser("publish")
    make.add_argument("seller", type=Path)
    make.add_argument("--campaign", required=True)
    make.add_argument("--revision", required=True, type=int)
    make.add_argument("--typed", action="store_true")
    correct = sub.add_parser("revise")
    correct.add_argument("previous", type=Path)
    correct.add_argument("seller", type=Path)
    correct.add_argument("--typed", action="store_true")
    check = sub.add_parser("resume")
    check.add_argument("local", type=Path)
    check.add_argument("files", nargs="+", type=Path)
    check.add_argument("--at", required=True)
    check.add_argument(
        "--save-current",
        type=Path,
        help="Keep the highest public revision in a new file",
    )
    args = cli.parse_args()
    try:
        if args.cmd == "publish":
            print(
                render(
                    args.campaign, args.revision, perks.read(args.seller), args.typed
                )
            )
        elif args.cmd == "revise":
            print(
                revise(read_notice(args.previous), perks.read(args.seller), args.typed)
            )
        else:
            require(1 <= len(args.files) <= 64)
            local = perks.read(args.local)
            messages = [read_notice(p) for p in args.files]
            result = plan(local, args.at, messages)
            if (
                args.save_current
                and "revision" in result
                and result["status"] != "expired"
            ):
                text = render(*choose(messages))
                with args.save_current.open("xb") as stream:
                    stream.write((text + "\n").encode("ascii"))
            print(json.dumps(result))
    except (OSError, ValueError, RecursionError):
        cli.error("Check local approval and consistent revisions for this campaign.")


if __name__ == "__main__":
    main()
