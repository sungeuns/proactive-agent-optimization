"""Build the second seller version from the measured, frozen 300-row control."""

from hashlib import sha256
from pathlib import Path

PHP = Path(__file__).resolve().parents[1] / "tools/offerwatch_renew_bulletin_woo.php"
PIN = "ffe4b83e56b27103adb5d8c612d880e4d046c13b26cf35dae1483be6a986f9c6"


def plugin():
    data = PHP.read_bytes()
    if sha256(data).hexdigest() != PIN:
        raise ValueError("review the new seller source before deriving the pilot")
    begin = data.index(b"        $more = !$catalog")
    end = data.index(b"        return [$items, $next, $more];", begin)
    return (
        data[:begin]
        + b"        $more = false; // All approved sales fit the 1000-product store cap.\n"
        + data[end:]
    ).replace(b"Version: 0.1.0", b"Version: 0.2.0")
