"""Rebuild offline inputs used by historical checks for the lifetime of a run."""

import errno
import os
from contextlib import ExitStack, contextmanager
from importlib import import_module
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def builds():
    from optional import catch_renew_roster_kit, lantern_latch_pulse_assistant_kit
    from tools import pilot_kit

    # A few bundles read the app from disk. Yield the apps before the bundles.
    apps = ("arrival", "daybook", "intraday", "stitch")
    for tag in apps:
        app = import_module(f"optional.catch_renew_{tag}_app")
        yield app.APP.name, app.package()
    yield catch_renew_roster_kit.APP.name, catch_renew_roster_kit.guarded()
    for tag in (
        *apps,
        "backstop",
        "bridge",
        "handoff",
        "mirror",
        "pool",
        "postmark",
        "usual",
        "reprice",
        "rateshift",
        "livecross",
        "quietbell",
    ):
        kit = import_module(f"optional.catch_renew_{tag}_kit")
        yield kit.KIT.name, kit.bundle()
    yield (
        lantern_latch_pulse_assistant_kit.ZIP.name,
        lantern_latch_pulse_assistant_kit.build(),
    )

    pilot = pilot_kit.package()
    yield pilot_kit.ZIP.name, pilot
    with ZipFile(BytesIO(pilot)) as archive:
        for tag in (
            "Native",
            "Wire",
            "Swift",
            "Shift",
            "Launch",
            "Settle",
            "Notice",
            "Handoff",
            "Next",
            "Ledger",
            "Agenda",
            "Packing",
            "Bouquet",
            "Evening",
            "Retime",
            "Cutoff",
            "Sprint",
        ):
            name = f"OfferWatch-{tag}.zip"
            yield name, archive.read(f"{pilot_kit.NAME}/{name}")


def _remove_file(path, created, data):
    if path.resolve() != path or not path.is_file():
        return
    if os.path.samestat(path.stat(), created) and path.read_bytes() == data:
        path.unlink()


def _remove_empty(folder):
    try:
        folder.rmdir()
    except OSError as error:
        if error.errno not in (errno.ENOENT, errno.ENOTEMPTY):
            raise


@contextmanager
def prepared(root=ROOT, builder=builds):
    """Leave existing inputs untouched, including on failed or interrupted checks."""
    folder = root / "artifacts"
    if folder.is_symlink():
        raise ValueError("Expected a local artifacts directory.")
    with ExitStack() as cleanup:
        if not folder.exists():
            folder.mkdir()
            cleanup.callback(_remove_empty, folder)
        for name, data in builder():
            if not name or Path(name).name != name or name == "..":
                raise ValueError("Expected a single file name.")
            target = folder / name
            for path in (target, root / name):
                if path.is_symlink() or (
                    path.exists() and (not path.is_file() or path.read_bytes() != data)
                ):
                    raise ValueError(f"Different or unsafe replay input at {path}")
            if not target.exists():
                with target.open("xb") as output:
                    cleanup.callback(
                        _remove_file, target, os.fstat(output.fileno()), data
                    )
                    output.write(data)
        yield
