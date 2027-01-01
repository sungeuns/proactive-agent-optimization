"""Repeat the screen comparison, changing only the approved seller response cap."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_live as lab
from .catch_renew_bulletin_wide_source import plugin

if __name__ == "__main__":
    assert lab.tls.private()
    with tempfile.TemporaryDirectory() as t:
        path = Path(t) / "wide.php"
        path.write_bytes(plugin())
        with patch.object(lab.lab, "PLUGIN", path):
            lab.main()
