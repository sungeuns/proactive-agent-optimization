<?php
/** An opt-in local experiment. One serialized WP CLI publisher per product. */
namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;

function history_scope( int $id ): array {
    if ( ! allowed() || PHP_INT_SIZE < 8 || $id < 1 ) {
        return [];
    }
    $series = OFFERWATCH_TAG['series'] ?? null;
    $sku = OFFERWATCH_TAG['items'][ $id ] ?? null;
    if ( ! is_string( $series ) || ! preg_match( '/^[a-zA-Z][a-zA-Z0-9_.-]{0,47}$/D', $series )
        || ! is_string( $sku ) || ! in_array( OFFERWATCH_TAG['history'] ?? null, [ 'current', 'two', 'peaks' ], true ) ) {
        return [];
    }
    return [ $id, $sku, $series, OFFERWATCH_TAG['until'] ];
}

function history_name( int $id ): string {
    return 'offerwatch_local_history_' . $id;
}

/** Cut marks the last revision lost to capacity. Values are end-of-run revisions. */
function history_next( array $list, int $cut, int $limit, bool $peaks, int $rev, int $before, int $total, bool $rose ): array {
    if ( $before !== $total ) {
        // Only the last revision of an upward run can prove an intervening peak.
        if ( ! $peaks || $rose ) {
            $list[] = [ $rev, $before ];
        }
        if ( $peaks ) {
            while ( $list && $list[ count( $list ) - 1 ][1] <= $total ) {
                array_pop( $list );
            }
        }
        if ( count( $list ) > $limit ) {
            $cut = array_shift( $list )[0];
        }
    }
    return [ $list, $cut ];
}

/** Call once after each public change, with the previous revision. No web writer. */
function publish_history( int $id, int $expected ): int {
    if ( 'cli' !== PHP_SAPI || ! function_exists( 'wc_get_product' ) || get_current_user_id()
        || $expected < 0 || $expected >= 999999999999 || ! empty( $_COOKIE ) || ! empty( $_POST ) ) {
        return 0;
    }
    $scope = history_scope( $id );
    if ( ! $scope ) {
        return 0;
    }
    $name = history_name( $id );
    $old = get_option( $name, null );
    if ( null === $old ) {
        if ( $expected ) {
            return 0;
        }
    } elseif ( ! is_array( $old ) || ( $old['rev'] ?? 0 ) !== $expected || ( $old['scope'] ?? [] ) !== $scope ) {
        return 0;
    }
    $product = wc_get_product( $id );
    $q = estimate( $product );
    if ( ! $q || $q['id'] !== $id || $q['sku'] !== $scope[1] || history_scope( $id ) !== $scope ) {
        return 0;
    }
    $next = [
        'scope' => $scope, 'rev' => $expected + 1,
        'unit' => $q['unit'], 'fee' => $q['shipping'],
    ];
    $total = $q['total'];
    $previous = $old ? $old['unit'] + $old['fee'] : $total;
    $rose = $old['rose'] ?? false;
    $next['rose'] = $total === $previous ? $rose : $total > $previous;
    foreach ( [ 'two' => 2, 'peaks' => 8 ] as $key => $limit ) {
        [ $list, $cut ] = $old[ $key ] ?? [ [], 0 ];
        $next[ $key ] = history_next( $list, $cut, $limit, 'peaks' === $key, $expected, $previous, $total, $rose );
    }
    $saved = $old ? update_option( $name, $next, false ) : add_option( $name, $next, '', false );
    return $saved && get_option( $name ) === $next ? $next['rev'] : 0;
}

/** This block is only emitted in the short guest card after a matching publication. */
function history_block( array $q ): string {
    $scope = history_scope( $q['id'] );
    if ( ! $scope || get_current_user_id() || $q['sku'] !== $scope[1] ) {
        return '';
    }
    $record = get_option( history_name( $q['id'] ), [] );
    if ( ( $record['scope'] ?? [] ) !== $scope || $record['unit'] !== $q['unit'] || $record['fee'] !== $q['shipping'] ) {
        return '';
    }
    $format = OFFERWATCH_TAG['history'];
    [ $rows, $cut ] = 'current' === $format ? [ [], $record['rev'] - 1 ] : $record[ $format ];
    $json = wp_json_encode( [
        'v' => 1, 'series' => $scope[2], 'id' => $scope[0], 'sku' => $scope[1],
        'rev' => $record['rev'], 'unit' => $record['unit'], 'fee' => $record['fee'],
        'mode' => $format, 'cut' => $cut, 'prior' => $rows,
    ], JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT );
    return $json ? '<script type="application/json" id="ow-history">' . $json . "</script>\n" : '';
}
