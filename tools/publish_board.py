"""Refresh three public examples from one HTTPS Woo test store on this computer."""

import argparse
import http.client
import json
import os
import re
import secrets
import socket
import ssl
import tempfile
import time
from pathlib import Path

from . import board, woo_watch

FIELDS = (
    "id,sku,permalink,type,prices,is_purchasable,is_in_stock,is_on_backorder,"
    "extensions.offerwatch-delivery"
)


def read_once(host, ids, port, ca):
    """Use the shop name for TLS and Host. Always connect to the loopback device."""
    board.require(
        isinstance(host, str)
        and len(host) <= 253
        and re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
        )
    )
    board.require(
        isinstance(ids, str)
        and re.fullmatch(r"[1-9][0-9]{0,11}(?:,[1-9][0-9]{0,11}){0,99}", ids)
    )
    wanted = [int(x) for x in ids.split(",")]
    board.require(len(set(wanted)) == len(wanted) and 0 < port < 65536)
    mark = secrets.token_hex(16)
    path = (
        "/wp-json/wc/store/v1/products?per_page=100&_fields="
        + FIELDS
        + "&offerwatch_check="
        + mark
        + "&include="
        + ids
    )
    ctx = ssl.create_default_context(cafile=ca)
    clock = time.monotonic()
    with (
        socket.create_connection(("127.0.0.1", port), timeout=5) as tcp,
        ctx.wrap_socket(tcp, server_hostname=host) as sock,
    ):
        req = (
            f"GET {path} HTTP/1.1\r\nHost: {host}\r\nAccept: application/json\r\n"
            "Cache-Control: no-cache\r\nConnection: close\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            board.require(
                response.status == 200
                and response.headers.get_content_type() == "application/json"
                and response.getheader("Age", "0") == "0"
                and response.getheader("Content-Encoding", "identity") == "identity"
            )
            raw = response.read(woo_watch.LIMIT + 1)
    board.require(len(raw) <= woo_watch.LIMIT and time.monotonic() - clock < 9)
    rows = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=woo_watch.unique,
        parse_constant=woo_watch.unsupported,
    )
    board.require(
        isinstance(rows, list)
        and len(rows) == len(wanted)
        and {p["id"] for p in rows} == set(wanted)
    )
    value = board.build(rows, mark, int(time.time()))
    board.require(value["origin"] == "https://" + host)
    return value


def replace(folder, value, *, priority=None):
    """Stage all outputs and publish the machine-readable JSON last."""
    # Preserve canonical JSON order. A text-only client may only see the first rows.
    visible = value
    if priority:
        visible = value | {
            "rows": sorted(value["rows"], key=lambda row: row[0] not in priority)
        }
    outputs = {
        "offerwatch-board.txt": board.visible(visible, False),
        "offerwatch-board.html": board.visible(visible),
        board.NAME: board.encode(value),
    }
    board.require(folder.is_dir() and folder.resolve() == folder.absolute())
    with tempfile.TemporaryDirectory(dir=folder, prefix=".ow-") as tmp:
        for name, body in outputs.items():
            dest = folder / name
            board.require(
                not dest.is_symlink() and (not dest.exists() or dest.is_file())
            )
            path = Path(tmp) / name
            path.write_bytes(body)
            path.chmod(0o644)
        board.require(0 <= time.time() - value["read"] <= 15)
        for name in outputs:
            os.replace(Path(tmp) / name, folder / name)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(
            2,
            "Expected a local test host, comma-separated product IDs and an existing dedicated directory.\n",
        )


def main():
    cli = Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument(
        "host", help="TLS host name only. The connection always goes to 127.0.0.1."
    )
    cli.add_argument(
        "ids", help="1 to 100 merchant-approved product IDs, comma-separated"
    )
    cli.add_argument(
        "folder",
        type=Path,
        help="dedicated folder, replaces offerwatch-board.json, .html, .txt",
    )
    cli.add_argument("--port", type=int, default=443)
    cli.add_argument("--ca", type=Path, help="test CA file for this connection only")
    cli.add_argument(
        "--rounds", type=int, default=1, help="1 to 360 reads with a 10-second interval"
    )
    args = cli.parse_args()
    if not 1 <= args.rounds <= 360:
        cli.error("rounds")
    for n in range(args.rounds):
        start = time.monotonic()
        try:
            board.require(args.folder.is_dir() and not args.folder.is_symlink())
            value = read_once(args.host, args.ids, args.port, args.ca)
            replace(args.folder, value)
        except (
            OSError,
            ValueError,
            TypeError,
            http.client.HTTPException,
            KeyError,
            AttributeError,
            IndexError,
            OverflowError,
            RecursionError,
        ):
            cli.exit(
                1,
                "Stopped. Check the local HTTPS store, approved products, timestamps and output directory.\n",
            )
        print(json.dumps({"round": n + 1, "rows": len(value["rows"])}), flush=True)
        if n + 1 < args.rounds:
            time.sleep(max(0, 10 - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
