"""Build the same offline MV3 example for unpacked testing and the public kit."""

import hashlib
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def icon():
    def chunk(name, data):
        return (
            struct.pack(">I", len(data))
            + name
            + data
            + struct.pack(">I", zlib.crc32(name + data))
        )

    def color(x, y):
        dx, dy = x - 31, y - 31
        r = dx * dx + dy * dy
        if (
            22**2 <= r <= 25**2
            or abs(dx) <= 2
            and -16 <= dy <= 1
            or 0 <= dx <= 12
            and abs(dy - dx // 2) <= 2
        ):
            return bytes((214, 255, 188))
        return bytes((17, 82, 69))

    rgb = b"".join(b"\0" + b"".join(color(x, y) for x in range(64)) for y in range(64))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rgb, 9))
        + chunk(b"IEND", b"")
    )


def files():
    folder = ROOT / "examples/renew-doorbell/extension"
    items = {
        p: (folder / p).read_bytes()
        for p in ("manifest.json", "worker.js", "popup.js", "popup.css", "popup.html")
    }
    for name in ("encore", "doorbell"):
        fn = "offerwatch_renew_" + name + ".js"
        items[fn] = (ROOT / "tools" / fn).read_bytes()
    return dict(items, **{"clock.png": icon()})


def hashes():
    return {name: hashlib.sha256(raw).hexdigest() for name, raw in files().items()}
