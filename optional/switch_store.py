"""Real WP-CLI reads and separate guest carts in an isolated shipping-class lab."""

import json
import subprocess
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import meter_cli, meter_probe
from . import zone_sparse_store as sparse

SCRIPT = meter_probe.SCRIPT.with_name("switch.php")
SKUS = sparse.SKUS
public = sparse.public


def _hook():
    # Extend only the in-memory lab bootstrap. Keep the original sparse roles
    # and their fixed 301/0 policy guards unchanged.
    helpers = sparse._hook()
    source = Path(sparse.__file__).with_suffix(".php")
    include = "require " + json.dumps(str(source)) + ";"
    require(helpers.count(include) == 1)
    body, marker, _ = source.read_text().partition("if ($role === 'sparse_seed'")
    require(marker and body.startswith("<?php\n") and "function sparse_quote(" in body)
    roles = (
        "'switch_ids','switch_set','switch_fees','switch_quote','switch_check',"
        "'switch_schedule','switch_finish'"
    )
    route = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    return helpers.replace(
        helpers.partition("],true))")[0], "if (in_array($role,[" + roles, 1
    ).replace(include, body.removeprefix("<?php\n") + route)


def _export(runtime, ids, reject):
    command = [
        runtime["root"] / "wp",
        "--skip-packages",
        "eval-file",
        SCRIPT,
        ",".join(map(str, ids)),
    ]
    result = subprocess.run(
        command,
        cwd=runtime["site"],
        env=runtime["env"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=35,
        check=False,
    )
    if reject:
        require(
            result.returncode != 0
            and not result.stdout
            and b"Review the approved IDs" in result.stderr
        )
        return None
    require(
        result.returncode == 0 and result.stdout.count(b"\n") == 1,
        "Isolated WP-CLI failed to confirm the selected products and delivery zones.",
    )
    return json.loads(result.stdout, object_pairs_hook=unique)


@contextmanager
def store():
    """Yield ask, export([ids]), approved IDs and a private, transient CLI environment."""
    lab = sparse.zone_store.fold_store.tray.bounds_store.lab
    original = meter_probe.store
    state = {}

    @contextmanager
    def shared():
        with original(with_runtime=True) as (ask, ids, cli, runtime):
            state.update(runtime)
            yield ask, ids, cli

    with (
        patch.object(lab, "HOOK", _hook() + lab.HOOK),
        patch.object(meter_probe, "store", shared),
        sparse.store() as ask,
    ):
        ids = ask("switch_ids")
        require(
            type(ids) is list
            and len(ids) == 100
            and ids == sorted(set(ids))
            and all(type(x) is int and x > 0 for x in ids)
        )
        root = state["root"]
        meter_cli.wrapper(root)
        state["site"] = root / "wordpress"
        state["env"] = state["env"] | {"PATH": str(root) + ":" + state["env"]["PATH"]}
        # WP-CLI accepts a parent configuration. The cart bootstrap keeps its
        # separate local configuration, so concurrent reads never race on it.
        config = root / "wp-config.php"
        with config.open("x") as f:
            f.write(meter_probe.CONFIG.replace("__DIR__.'/'", "__DIR__.'/wordpress/'"))
        approved = tuple(ids)

        def export(numbers=None, *, reject=False):
            return _export(state, approved if numbers is None else numbers, reject)

        try:
            yield ask, export, ids, state
        finally:
            config.unlink()
            state.clear()


def fees(ask, normal, special):
    require(all(type(n) is int and n in (0, 301) for n in (normal, special)))
    result = ask("switch_fees", normal=normal, special=special)
    require(result == [normal, special] and all(type(v) is int for v in result))
    return result


def set_classes(ask, indices):
    require(type(indices) is list and len(indices) <= 100)
    require(
        all(type(i) is int and 0 <= i < 100 for i in indices)
        and len(indices) == len(set(indices))
    )
    result = ask("switch_set", indices=indices)
    require(result == {"saved": len(indices)})
    return result


def quote(ask, skus, postcode):
    def query(_role, **kwargs):
        return ask("switch_quote", **kwargs)

    return sparse.quote(query, skus, postcode)


def _price(ask, role, end_ms, expected):
    require(type(end_ms) is int and end_ms > 0 and end_ms % 1000 == 0)
    result = ask(role, until=end_ms)
    require(result == {"price": expected, "until": end_ms})
    return result["price"]


def schedule(ask, end_ms):
    """Give X38 alone an exclusive sale deadline on a whole Unix second."""
    return _price(ask, "switch_schedule", end_ms, 9738)


def finish(ask, end_ms):
    """Run the Woo scheduler after the deadline and verify X38's regular price."""
    return _price(ask, "switch_finish", end_ms, 11000)
