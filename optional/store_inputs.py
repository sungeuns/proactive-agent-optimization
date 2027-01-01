"""Verify local price inputs. Only --fetch requests missing public archive files."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.request import urlopen

from optional.store_prices import MANIFEST, ROOT, validate_files

SOURCE = "https://raw.githubusercontent.com/scos-lab/steamcozy-prices/"
LIMIT = 8_500_000


def check(folder, fetch=False):
    manifest = json.loads(MANIFEST.read_bytes())
    revision = manifest["revision"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Invalid revision")
    if fetch:
        folder.mkdir(parents=True, exist_ok=True)
    verified = 0
    for row in validate_files(manifest):
        path = folder / Path(row["path"]).name
        missing = not path.exists()
        if missing and fetch:
            with urlopen(SOURCE + revision + "/" + row["path"], timeout=60) as response:
                raw = response.read(LIMIT + 1)
        elif not missing:
            with path.open("rb") as file:
                raw = file.read(LIMIT + 1)
        else:
            raise ValueError(
                "Input missing. Use --fetch to download the archive sample."
            )
        if len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError(
                "Unexpected price file. Existing files are left unchanged."
            )
        if missing:
            with path.open("xb") as f:
                f.write(raw)
        verified += 1
    return verified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Download missing public CSVs, up to 187 MB in total",
    )
    opts = parser.parse_args()
    try:
        print(check(ROOT / "artifacts/steam", opts.fetch), "price files verified")
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
