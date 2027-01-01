"""Repeat with the store timezone configured at installation, before seeding."""

import importlib.util
import sys
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

from . import lantern_channel_clock as c
from .lantern_discovery import sha


def measure(zone):
    # The existing HTTP harness imports a fresh runtime per installation.
    # Bind the existing store(zone=...) argument only inside that local import.
    fixture = c.s.lab.h.lab

    def spec_for_lab(name, origin):
        c.s.require(
            name == "ow_turns_batch" and origin == fixture.runtime.__file__,
            "Unexpected module",
        )
        spec = importlib.util.spec_from_file_location(name, origin)
        load = spec.loader.exec_module

        def load_zoned(module):
            load(module)
            module.store = partial(module.store, zone=zone)

        spec.loader.exec_module = load_zoned
        return spec

    proxy = SimpleNamespace(
        util=SimpleNamespace(
            spec_from_file_location=spec_for_lab,
            module_from_spec=importlib.util.module_from_spec,
        )
    )
    files = (
        "optional/lantern_channel_zone.py",
        "research/lantern-channel-zone-plan.ko.md",
    )
    hashes = {f: sha(f) for f in files}
    with patch.object(fixture, "importlib", proxy):
        out = c.measure(zone)
    c.s.require(hashes == {f: sha(f) for f in files}, "Changed source")
    out["sources"].update(hashes)
    return out


if __name__ == "__main__":
    for zone in sys.argv[1:]:
        c.keep(measure(zone))
