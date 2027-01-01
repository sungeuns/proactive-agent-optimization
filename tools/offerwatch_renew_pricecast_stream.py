"""Small public SSE publisher. Host owns transport, clock, authorization and retries."""

import runpy
import zlib
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_pricecast as cast
else:
    cast = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("cast.py"))))

fg = cast.fg
MODES = ("full", "json", "compact", "zipjson", "zipcompact")


def stream(quotes, mode="compact"):
    """Yield one HTTP entity chunk per complete event and any gzip trailer."""
    cast.need(mode in MODES)
    encoder = zlib.compressobj(6, wbits=31) if mode.startswith("zip") else None
    previous = None
    for q in quotes:
        frame = cast.event(q, previous, mode=mode.removeprefix("zip"))
        previous = q
        if encoder:
            frame = encoder.compress(frame) + encoder.flush(zlib.Z_SYNC_FLUSH)
        yield frame
    cast.need(previous is not None)
    if encoder:
        yield encoder.flush(zlib.Z_FINISH)


def fields(mode):
    cast.need(mode in MODES)
    return (
        b"Content-Type: text/event-stream\r\nCache-Control: no-store, no-transform\r\n"
        + (b"Content-Encoding: gzip\r\n" if mode.startswith("zip") else b"")
    )
