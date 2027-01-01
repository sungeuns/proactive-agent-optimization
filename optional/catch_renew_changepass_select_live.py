"""One read from a live authoritative origin. Same checkpoint for both alternatives."""

import json
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_changepass_live as source
from . import catch_renew_wave_live as shop


def compare(ctx, desks, pool, rep, scene, fmt, method, sale, base):
    sequence = ("single", "choose", "choose", "single") * 3
    return [source.read(ctx, name, prior=scene == "lag") for name in sequence]


def study(root, mode):
    with shop.lab.service(root) as ctx:
        ask, meta, _, _, log = ctx
        meta["expanded"] = ask("shelf", op="expand", keys=source.SKUS[8:])
        meta["records"] = [
            source.case(ctx, None, None, scene, False) for scene in source.SCENES
        ]
        meta["metrics"] = [json.loads(line) for line in log.read_text().splitlines()]
    return meta


if __name__ == "__main__":
    edge = (
        Path(__file__)
        .with_name("catch_renew_changepass_select.php")
        .read_text()
        .removeprefix("<?php")
    )
    old = Path.read_text

    def modified(path, *args, **kw):
        raw = old(path, *args, **kw)
        if path.name == "catch_renew_changepass.php":
            return "<?php" + edge + raw.removeprefix("<?php")
        return raw

    with (
        patch.object(Path, "read_text", modified),
        patch.object(shop, "study", study),
        patch.object(source, "FORMATS", ("json",)),
        patch.object(source, "METHODS", ("pair",)),
        patch.object(source, "attempt", compare),
    ):
        source.main("first")
