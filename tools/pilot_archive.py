"""Resolve the same published Pilot in a checkout or an unpacked preview."""

from pathlib import Path


def current_pilot(root: Path) -> Path:
    filename = "OfferWatch-Pilot.zip"
    copies = []
    for path in (root / "artifacts" / filename, root / filename):
        if not path.exists() and not path.is_symlink():
            continue
        if path.resolve() != path or not path.is_file():
            raise ValueError("Expected a regular local Pilot archive.")
        copies.append(path)
    if not copies:
        raise FileNotFoundError("Pilot ZIP missing.")
    if len(copies) == 2 and copies[0].read_bytes() != copies[1].read_bytes():
        raise ValueError("The two local Pilot ZIPs differ.")
    return copies[0]
