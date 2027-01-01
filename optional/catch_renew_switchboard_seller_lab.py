"""Install both pilots as a single ephemeral MU plugin in the isolated Woo lab."""

import json
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_native_live as lab
from .catch_renew_bulletin_wide_source import plugin

SOURCE = lab.ROOT / "tools/offerwatch_renew_switchboard_woo.php"


def combined(directory):
    """The loopback router sets seller IDs. CLI commands need the same allowlist."""
    lab.need(directory.parent.parent == Path("/tmp") and directory.name == "private")
    header = (
        b"<?php\n"
        b"if (PHP_SAPI === 'cli' && !defined('OFFERWATCH_BULLETIN_IDS')) {\n"
        b" define('OFFERWATCH_BULLETIN_IDS', json_decode(file_get_contents(getenv('OW_LAB').'/lab-ids'),true,2,JSON_THROW_ON_ERROR));\n"
        b"}\n"
        b"define('OFFERWATCH_SWITCHBOARD_DIR', "
        + json.dumps(str(directory)).encode()
        + b");\n"
    )
    return (
        header
        + plugin().removeprefix(b"<?php")
        + b"\n"
        + SOURCE.read_bytes().removeprefix(b"<?php")
    )


@contextmanager
def shop(count=1):
    """Yield the usual Woo lab tuple plus the private signal directory."""
    lab.need([name for _, name in socket.if_nameindex()] == ["lo"])
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        directory = root / "private"
        directory.mkdir(mode=0o700)
        path = root / "plugins.php"
        path.write_bytes(combined(directory))
        with patch.object(lab, "PLUGIN", path), lab.shop(count) as args:
            yield *args, directory
