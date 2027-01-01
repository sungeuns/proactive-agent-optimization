"""Seller-side pilot. Preserve the source clock and bind a complete product roster."""

import csv
import fcntl
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

from tools import lantern_latch_pulse_csv as feed
from tools import offerwatch_catch_wake as wake

pages = wake.ring.pages
need = wake.need
MAX_FILE = wake.ring.follow.MAX_FILE
PROFILE = "KR-single-no-extras-v1"
VERSION = "OfferWatch-Source-1"


def stamp(raw):
    return hashlib.sha256(raw).hexdigest()


def parse(raw):
    """Explicit unavailable rows break continuity. Missing or malformed rows cannot do so."""
    need(type(raw) is bytes and 0 < len(raw) <= feed.LIMIT)
    records = feed.records(raw.decode("utf-8-sig"))
    fields = next(records, [])
    need(feed.REQUIRED <= set(fields) and len(fields) == len(set(fields)))
    need(set(fields) <= feed.KNOWN)
    stock = fields.index("availability")
    i = fields.index("id")
    absent = set()
    prepared = io.StringIO(newline="")
    writer = csv.writer(prepared, lineterminator="\r\n")
    writer.writerow(fields)
    for count, cells in enumerate(records, 1):
        need(count <= feed.MAX_ROWS and len(cells) == len(fields))
        if cells[stock] in ("out_of_stock", "out of stock"):
            absent.add(cells[i])
            cells[stock] = "in_stock"
        writer.writerow(cells)
    checked = feed.read(prepared.getvalue().encode("utf-8") if absent else raw)
    totals = {}
    roster = {}
    for sku, (price, fee, identity) in checked["items"].items():
        # Never case-fold two variants into the same public SKU.
        wake.name(sku, pages.SKU)
        fields_by_name = dict(zip(feed.IDENTITY, json.loads(identity), strict=True))
        need(any(fields_by_name[key] for key in ("mpn", "gtin", "link")))
        roster[sku] = identity
        if sku not in absent:
            totals[sku] = price + fee
    pages.snapshot(totals)
    return checked["at"] // 1000, totals, stamp(wake.encode(roster))


def existing(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return b""
    return wake.source.load(path)


def install(directory, path, prior, body):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "next"
        with tmp.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        need(existing(path) == prior)
        if prior:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
        os.fsync(directory)


def receipt(status, at, body, units):
    return {
        "status": status,
        "end": at,
        "bytes": len(body),
        "sha256": stamp(body),
        "units": units,
    }


def publish(series, public_path, raw_bytes):
    """Post by source second. Replay identical input on either side of a process crash."""
    wake.name(series, wake.SERIES)
    at, totals, roster = parse(raw_bytes)
    need(at <= wake.millis() // 1000)
    digest = stamp(raw_bytes)
    path = Path(public_path).absolute()
    need(path.resolve() == path and not path.name.startswith("."))
    marker = path.with_name("." + path.name + ".origin")
    scope = [VERSION, PROFILE, series, roster]
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = existing(path)
        source = existing(marker)
        prior = stamp(before)
        if source:
            need(len(source) <= 1024)
            row = wake.decode(source)
            need(wake.encode(row) == source and type(row) is list and row[:4] == scope)
            previous, current, observed, original = row[4:]
            wake.positive(observed)
            for token in (previous, current, original):
                need(type(token) is str and re.fullmatch("[a-f0-9]{64}", token))
            if prior == current:
                need(before and at >= observed)
                if at == observed:
                    need(original == digest)
                    return receipt("unchanged", at, before, len(totals))
            else:
                # A power loss between receipt and journal leaves a single pending
                # revision. Nothing else can be appended until this input is replayed.
                need(prior == previous and at == observed and original == digest)
        else:
            need(not before)
        tables = []
        if before:
            card = wake.source.metadata(before, series)
            need(card["lines"] < wake.ring.follow.MAX_LINES and card["end"] < at)
            last = {}
            for _, _, edits in wake.ring.follow.journal(before, series, card["end"]):
                wake.ring.apply(last, edits)
            tables.append([card["end"], last])
        tables.append([at, totals])
        body = before + pages.publish(series, tables) + b"\n"
        need(len(body) <= MAX_FILE)
        # Only the canonical journal goes to agents. The private receipt contains
        # roster and source digests, never brand, link, GTIN, or user preferences.
        record = wake.encode([*scope, prior, stamp(body), at, digest])
        if source and prior != current:
            need(record == source)
        else:
            install(directory, marker, source, record)
        install(directory, path, before, body)
        return receipt("posted", at, body, len(totals))
    finally:
        os.close(directory)
