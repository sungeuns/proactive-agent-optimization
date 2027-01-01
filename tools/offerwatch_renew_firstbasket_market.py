"""Seller-managed public file and a subscribe-once MCP resource with cursor reads."""

import os
import re
import stat
import tempfile
from pathlib import Path

from . import offerwatch_catch_origin_mcp as origin
from . import offerwatch_renew_firstbasket as relay

need = relay.need
CURSOR = origin.URI + "?after="


def read(path):
    info = path.lstat()
    need(
        path.resolve(strict=True) == path.absolute()
        and stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and 0 < info.st_size <= relay.MAX
    )
    signature = origin.signature(info)
    with path.open("rb") as f:
        need(signature == origin.signature(os.fstat(f.fileno())))
        raw = f.read(info.st_size + 1)
        need(
            len(raw) == info.st_size
            and signature
            == origin.signature(os.fstat(f.fileno()))
            == origin.signature(path.lstat())
        )
    return relay.decode(raw), signature


def publish(path, read_items, fee, threshold, clock, shop, series, until):
    """Single, locked observation and atomic replacement in a trusted directory."""
    import fcntl

    directory = path.parent
    need(directory.resolve() == directory.absolute())
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        need(not path.is_symlink())
        prior, stamp = read(path) if path.exists() else (None, None)
        if prior is not None:
            need(relay.shape(prior) == (shop, series, until))
            relay.validate(prior)
        relay.label(shop)
        relay.label(series)
        relay.number(fee, 10**9, 0)
        relay.number(threshold, 10**10)
        need(clock() < relay.number(until, 4102444801) * 1000)
        items = read_items()
        new = relay.observe(
            prior, items, fee, threshold, clock() // 1000, shop, series, until
        )
        raw = relay.encode(new)
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            temp = Path(f.name)
            try:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
                need(
                    (origin.signature(path.lstat()) if stamp else os.path.lexists(path))
                    == (stamp or False)
                )
                os.replace(temp, path)
                os.fsync(fd)
            finally:
                temp.unlink(missing_ok=True)
        return {
            "edition": new["to"],
            "changed": len(new["frames"][-1][-1]),
            "bytes": len(raw),
        }
    finally:
        os.close(fd)


class Session(origin.Session):
    previous = None

    def read(self):
        try:
            doc, stamp = read(self.path)
            need(doc.get("from") == 0 if type(doc) is dict else False)
            if self.previous is None:
                relay.validate(doc)
            else:
                relay.merge(self.previous, doc)
            text = relay.encode(doc).decode("ascii")
        except (RecursionError, IndexError, KeyError) as err:
            raise ValueError from err
        self.previous = doc
        self.at, self.stamp, self.rejected = doc["to"], stamp, None
        return text

    def handle(self, request):
        query = None
        if type(request) is dict and request.get("method") == "resources/read":
            params = request.get("params")
            uri = params.get("uri") if type(params) is dict else None
            if (
                type(uri) is str
                and uri.startswith(CURSOR)
                and re.fullmatch(r"0|[1-9][0-9]{0,2}", uri[len(CURSOR) :])
            ):
                query = int(uri[len(CURSOR) :])
                request = request | {"params": params | {"uri": origin.URI}}
        response = super().handle(request)
        if not response or "result" not in response:
            return response
        result = response["result"]
        if query is not None and "contents" in result:
            if query > self.at:
                return origin.error(request["id"], -32602, "Invalid cursor")
            result["contents"][0].update(
                uri=uri,
                text=relay.encode(relay.packet(self.previous, query)).decode("ascii"),
            )
        if "resourceTemplates" in result:
            result["resourceTemplates"] = [
                {
                    "uriTemplate": CURSOR + "{after}",
                    "name": "Public changes after edition",
                    "mimeType": "application/json",
                }
            ]
        return response
