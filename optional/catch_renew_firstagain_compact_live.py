"""Store only historical totals and the current confirmed row, in a separate extension."""

import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstagain_totals as totals

from . import catch_renew_firstagain_area_live as area

lab = area.lab
runtime, need = lab.runtime, lab.need
CASES = (
    lab.CASES
    + area.CASES
    + [("long", [], [lab.ONE, *[(95000 - i, 5000) for i in range(1, 18)]], lab.CHEAP)]
)
STORE = """
    if ( $rows ) {
        $latest = array_pop( $rows );
        $rows[] = [ $latest[0], $latest[2] + $latest[3] ];
    }
    $total = $terms[0] + $terms[1];
    $rows = array_values( array_filter( $rows, static fn( $r ) => $r[1] > $total ) );
    $rows = array_slice( $rows, -15 );
    $rows[] = [ $seq, $at, $terms[0], $terms[1], $until ];
"""

READ = """
    $last = 0;
    $previous = 2000000000;
    $head = end( $rows );
    foreach ( array_slice( $rows, 0, -1 ) as $pair ) {
        if ( ! is_array( $pair ) || ! array_is_list( $pair ) || count( $pair ) !== 2
            || ! is_int( $pair[0] ) || ! is_int( $pair[1] ) || $pair[0] <= $last
            || $pair[1] < 1 || $pair[1] >= $previous ) return null;
        [ $last, $previous ] = $pair;
    }
    if ( ! is_array( $head ) || ! array_is_list( $head ) || count( $head ) !== 5
        || count( array_filter( $head, 'is_int' ) ) !== 5
        || $head[0] <= $last || $head[0] >= 9007199254740991
        || $head[1] < 1 || $head[1] > time() || $head[4] <= $head[1] || $head[4] >= 10000000000
        || $head[2] < 1 || $head[2] >= 110000 || $head[3] < 0 || $head[3] >= 1000000000
        || $head[2] + $head[3] >= $previous ) return null;
    return $rows;
"""


def variant():
    src = lab.seller.PLUGIN.read_text()
    src = (
        src[: src.index("    $last = 0;")]
        + READ
        + src[src.index("    return $rows;") + len("    return $rows;") :]
    )
    src = (
        src[: src.index("    $rows[] = [ $seq,")]
        + STORE
        + src[src.index("    if ( ! update_option(") :]
    )
    for old, new in [
        ("count( $rows ) > 8", "count( $rows ) > 16"),
        ("'offerwatch-firstagain'", "'offerwatch-firstagain-totals'"),
    ]:
        need(src.count(old) == 1)
        src = src.replace(old, new)
    return (
        src.replace("ow_firstagain_confirmed", "ow_firstagain_totals")
        .replace("FirstAgain (disposable", "FirstAgain Totals (disposable")
        .replace(
            "eight merchant-confirmed SKU and delivery observations",
            "up to fifteen historical totals and one current confirmation",
        )
    )


def measure():
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        lab.build(folder, "high")
        (folder / "again.php").write_text(variant())
        bridge = folder / "store.php"
        src = bridge.read_text()
        need(src.count("offerwatch-firstagain-peaks") == 1)
        bridge.write_text(src.replace("offerwatch-firstagain-peaks", totals.EXT))
        with (
            patch.object(runtime, "HERE", folder),
            patch.object(lab, "CASES", CASES),
            patch.object(lab, "peaks", totals),
            runtime.store("UTC", bytecode=True) as ask,
        ):
            return lab.run(ask, "high", folder)


if __name__ == "__main__":
    lab.root.emit({"finished": measure()})
