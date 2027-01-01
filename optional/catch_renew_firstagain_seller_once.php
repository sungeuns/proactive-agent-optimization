<?php
// Explicit local seller retry for a single sequential writer. Keep the pre-commit
// sequence fixed for one logical edit, including a retry after a lost response.
if ( PHP_SAPI !== 'cli' || ! defined( 'OW_FIRSTAGAIN_LAB' ) || true !== OW_FIRSTAGAIN_LAB
    || ! function_exists( 'ow_firstagain_publish' ) ) {
    return;
}

function ow_firstagain_once( $id, $until, $before ): array {
    if ( ! is_int( $before ) || $before < 0 || $before >= 9007199254740991
        || ! is_int( $until ) || $until <= time() || $until >= 10000000000 ) {
        return [];
    }
    $rows = ow_firstagain_history( $id );
    if ( $rows === null ) {
        return [];
    }
    $last = $rows ? end( $rows ) : null;
    $seq = $last[0] ?? 0;
    if ( $seq === $before ) {
        return ow_firstagain_publish( $id, $until );
    }
    if ( $seq !== $before + 1 || $last[4] !== $until
        || ow_firstagain_terms( $id ) !== [ $last[2], $last[3] ] || $until <= time() ) {
        return [];
    }
    return ow_firstagain_message( $rows );
}
