"""Fresh store replay of area-based eviction and an explicit one-won counterexample."""

from unittest.mock import patch

from . import catch_renew_firstagain_peaks_live as lab

runtime, need = lab.runtime, lab.need
CASES = [
    ("thin", [], [lab.ONE, *[(95000 - i * 100, 5000) for i in range(8)]], lab.CHEAP)
]
ORIGINAL = lab.variant
PHP = """
    if ( count( $rows ) === 8 ) {
        if ( $seq > 2000000000 || PHP_INT_SIZE < 8 ) return [];
        $best = PHP_INT_MAX;
        $drop = 0;
        foreach ( $rows as $i => $r ) {
            $prior = $i ? $rows[$i - 1][0] : 0;
            $next = $i === 7 ? $total : $rows[$i + 1][2] + $rows[$i + 1][3];
            $score = ( $r[0] - $prior ) * ( $r[2] + $r[3] - $next );
            if ( $score < $best ) {
                $best = $score;
                $drop = $i;
            }
        }
        array_splice( $rows, $drop, 1 );
    }
"""


def variant(policy):
    src = ORIGINAL(policy)
    marker = "if ( count( $rows ) === 8 ) array_splice( $rows, 0, 1 );"
    if policy == "high":
        need(src.count(marker) == 1)
        return src.replace(marker, PHP)
    return src


if __name__ == "__main__":
    # The existing high lane displays C in this follow-up so that the observer stays unchanged.
    with patch.object(lab, "variant", variant):
        for mode, cases in [("high", lab.CASES), ("anchor", CASES), ("high", CASES)]:
            with patch.object(lab, "CASES", cases):
                lab.root.emit({"finished": lab.measure(mode)})
