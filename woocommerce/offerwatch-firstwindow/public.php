<?php
/** Optional export for the same CLI-only test store. One publisher, no user input. */
if ( PHP_SAPI !== 'cli' || ! defined( 'OW_FIRSTWINDOW_LAB' ) || ! OW_FIRSTWINDOW_LAB
    || ! function_exists( 'ow_firstwindow_lookup' ) ) {
    return;
}

function ow_firstwindow_public( $id ): array {
    global $wpdb;
    $doc = ow_firstwindow_lookup( $id, 0 );
    if ( ! $doc || $doc['now'][4] <= time() ) {
        return [];
    }
    $table = $wpdb->prefix . 'ow_firstwindow';
    $last  = $wpdb->get_results(
        "(SELECT seq, total FROM $table ORDER BY seq DESC LIMIT 17)
         UNION DISTINCT (SELECT seq, total FROM $table ORDER BY seq ASC LIMIT 1)
         ORDER BY seq ASC", ARRAY_N
    );
    if ( ! $last || $wpdb->last_error ) {
        return [];
    }
    $points = array_map( static fn( $row ) => array_map( 'intval', $row ), $last );
    [ $seq, , $price, $fee ] = $doc['now'];
    if ( end( $points ) !== [ $seq, $price + $fee ] ) {
        return [];
    }
    unset( $doc['after'], $doc['peak'] );
    $doc['recent'] = array_slice( $points, -16 );
    $doc['ends'] = array_slice( $points, 0, -16 );
    return $doc;
}
