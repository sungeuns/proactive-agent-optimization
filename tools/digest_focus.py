"""Select exact, approved synthetic items from one complete decoded price bulletin."""

import argparse
import json
from pathlib import Path

from . import digest
from .digest import require
from .digest_groups import read, valid_time
from .shipping_update import public_code


def complete(raw, layout, count):
    """Recreate all duplicate representations. Expected count must come from outside the body."""
    require(type(raw) is bytes and 0 < len(raw) <= 1048576)
    require(
        layout in digest.OUTPUTS and type(count) is int and 1 <= count <= digest.MAX
    )
    text = raw.decode("ascii")
    if "\r" in text:
        require(
            "\r" not in text.replace("\r\n", "")
            and "\n" not in text.replace("\r\n", "")
        )
    else:
        text = text.replace("\n", "\r\n")
    if not text.endswith("\r\n"):
        require(text.endswith(("</p>", "</script>", "</table>", "</pre>")))
        text += "\r\n"
    head = text.split("\r\n", 1)[0]
    match = (
        digest.ROW.fullmatch(head)
        if layout in ("html", "inline", "tail")
        else digest.TOP.fullmatch(head)
    )
    require(match)
    end = match.groups()[-1]
    items = digest.inspect(text, layout, len(text))
    require(len(items) == count)
    doc = {"until": end, "offers": [[k, v] for k, v in items.items()]}
    require(text == digest.render(doc, layout))
    return doc


def focus(local, raw, layout, count):
    require(type(local) is dict and set(local) == {"synthetic_approved", "at", "watch"})
    require(local["synthetic_approved"] is True)
    names = local["watch"]
    require(type(names) is list and 1 <= len(names) <= digest.MAX)
    for name in names:
        public_code(name)
    require(len(set(names)) == len(names))
    doc = complete(raw, layout, count)
    if valid_time(local["at"]) >= valid_time(doc["until"]):
        return {"status": "expired"}
    lookup = dict(doc["offers"])
    return {
        "status": "recheck",
        "until": doc["until"],
        "hints": [[name, lookup[name]] for name in names if name in lookup],
        "absent": [name for name in names if name not in lookup],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("local", type=Path)
    cli.add_argument("body", type=Path)
    cli.add_argument("--format", choices=digest.OUTPUTS, required=True)
    cli.add_argument("--rows", type=int, required=True)
    args = cli.parse_args()
    try:
        with args.body.open("rb") as file:
            raw = file.read(1048577)
        result = focus(read(args.local), raw, args.format, args.rows)
    except (ValueError, RecursionError, OSError):
        cli.error(
            "Cannot validate the whole bulletin. Request the approved original and its expected count."
        )
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
