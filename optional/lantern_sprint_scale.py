"""True independent WP-CLI samples, warm individual carts, and one multi-address cart."""

import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from . import lantern_sprint_run as sprint
from .lantern_flash_run import (
    COUNT,
    ROOT,
    base,
    command,
    lab,
    need,
    recorded,
    route,
    wp,
)
from .lantern_route_trial import exact
from .lantern_sprint_worker import worker

COUNTS = (1, 2, 4, 8, 12)
MODES = ("cli", "separate", "group")
CODES = [
    "00000",
    "63119",
    "63120",
    "63122",
    *[f"{n}0000" for n in (1, 2, 3, 4, 5, 7, 8, 9)],
]
SETUP = lab.frame(free=95000, single=9000)
CONFIG = SETUP + [
    [i, [code], 5000, 95000 if i % 2 else 95001] for i, code in enumerate(CODES[4:], 1)
]


def sources():
    return (
        sprint.sources()
        | sprint.run.sources()
        | {"optional/lantern_sprint_scale.py": base.digest(Path(__file__).read_bytes())}
    )


def install(site):
    # Extend only the disposable fixture. Preserve real WC CRUD and the same producer.
    source = (ROOT / "optional/lantern_route.php").read_text()
    replacements = [
        ("__DIR__.'/woo/patch.php'", "'" + str(ROOT / "optional/woo/patch.php") + "'"),
        ("count($input)!==5", "count($input)!==13"),
        ("if (!$ids) {", "if (count($ids)!==4) exit(1); {"),
        (
            "$ids=[WC_Shipping_Zones::get_zone_by('instance_id', get_option('ow_methods')['flat_rate'])->get_id()];",
            "",
        ),
        ("['Prefix','Range','Exact']", "range(5,12)"),
        ("set_zone_name($name)", "set_zone_name('Extra '.$name)"),
    ]
    for old, new in replacements:
        need(source.count(old) == 1)
        source = source.replace(old, new)
    file = site.dir / "twelve.php"
    with file.open("x") as out:
        out.write(source)
    return route.tap.peak.decode(site.run(file, body=CONFIG))


def collision(site, proc, reader, sock):
    path = site.dir / "collision.sqlite"

    def edit(config):
        lab.edit(site, config)
        need(sock.recv(16) == b"tap")

    def stored():
        with closing(sqlite3.connect(path)) as db:
            return db.execute("SELECT * FROM sprint").fetchall()

    edit(lab.frame())
    packet, _ = sprint.publish(proc, path, reader)
    prior = stored()
    edit(lab.frame(single=4000))
    carts = proc.carts
    observed = []

    def interrupt(samples):
        proofs = carts(samples)
        observed.extend(proofs)
        edit(SETUP)
        return proofs

    with patch.object(proc, "carts", interrupt):
        try:
            sprint.publish(proc, path, reader)
        except ValueError:
            need(len(observed) == 1 and prior == stored())
        else:
            raise AssertionError("Changed revision was published")
    return {
        "before": packet["seq"],
        "checked": observed[0]["cart"]["totals"]["total_price"],
        "after": route.tap.peak.decode(stored()[0][2])["seq"],
        "final": route.prices(route.read(proc)[0])[4],
    }


def order():
    for backwards in (False, True):
        for n in COUNTS if not backwards else reversed(COUNTS):
            codes = CODES[:n]
            yield (codes[::-1], MODES[::-1]) if backwards else (codes, MODES)


def measure():
    before = sources()
    with (
        lab.isolated() as site,
        worker(site) as proc,
        route.tap.listen(site.dir) as sock,
    ):
        sock.settimeout(2)
        reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
        data = {
            "sources": before,
            "store": site.initial,
            "before": command(site, COUNT),
            "collision": collision(site, proc, reader, sock),
            "setup": install(site),
            "rows": [],
        }
        need(sock.recv(16) == b"tap")
        data["state"] = route.read(proc)[0]
        # Prime all three variants before alternating the order.
        for samples, modes in [([CODES[0]], MODES), *order()]:
            results = []

            def cli(codes):
                with ThreadPoolExecutor(4) as pool:
                    return list(pool.map(reader.call, codes))

            def separate(codes):
                return [proc.carts([c], standalone=True)[0] for c in codes]

            def group(codes):
                return proc.carts(codes, standalone=True)

            for name in modes:
                task = {"cli": cli, "separate": separate, "group": group}[name]
                results.append([name, recorded(task, samples)])
            print(len(samples), [(k, v[2] - v[0]) for k, v in results], flush=True)
            data["rows"].append(results)
        data["after"] = command(site, COUNT)
        data["stats"] = proc.stats
        exact(data["before"], data["after"])
        exact(before, sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())
