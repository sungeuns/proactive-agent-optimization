"""Capture synthetic opening hints from closed, offline Chromium tabs."""

import json
import subprocess
from pathlib import Path

_CHILD = Path(__file__).with_name("native-page.cjs").resolve()


def discover(start: int, end: int, observed: int | None = None) -> list[dict]:
    """Observe Unix seconds at setup only. No wall-clock waiting or scheduling."""
    if (
        type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= 253402268399
    ):
        raise ValueError("Expected an increasing public interval in Unix seconds")
    if observed is None:
        observed = start - 60
    if type(observed) is not int or not 0 <= observed <= 2**53 - 1:
        raise ValueError("Invalid observation time")
    payload = {"start": start, "end": end, "observed": observed}
    try:
        result = subprocess.run(
            ["node", str(_CHILD)],
            input=json.dumps(payload).encode(),
            capture_output=True,
            check=True,
            timeout=30,
        )
        rows = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise RuntimeError(
            "Offline merchant discovery failed. Check Node and Playwright."
        ) from None
    pairs = [(arm, reader) for arm in ("A", "B") for reader in ("limited", "strong")]
    if not isinstance(rows, list) or len(rows) != len(pairs):
        raise RuntimeError("Incomplete merchant observations")
    for row, (arm, reader) in zip(rows, pairs):
        if (
            not isinstance(row, dict)
            or row.keys() != {"arm", "reader", "start", "end", "sku", "closed"}
            or (row["arm"], row["reader"], row["sku"]) != (arm, reader, "Q")
            or row["closed"] is not True
            or not (
                (row["start"] is None and row["end"] is None)
                or (
                    observed < start
                    and type(row["start"]) is int
                    and type(row["end"]) is int
                    and (row["start"], row["end"]) == (start, end)
                )
            )
        ):
            raise RuntimeError("Invalid merchant observation")
    return rows
