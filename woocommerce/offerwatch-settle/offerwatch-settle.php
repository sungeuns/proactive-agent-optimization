<?php
/**
 * Plugin Name: OfferWatch Settle – Local trial
 * Description: Publish short estimates for pending packing edits in an existing local Store API response.
 * Version: 0.1.0
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-select
 * License: GPL-2.0-or-later
 */
namespace OfferWatch\Settle;

use function OfferWatch\SelectPanel\group;
use function OfferWatch\SelectPanel\requested;

defined( 'ABSPATH' ) || exit;

const KEY = 'offerwatch-settle';

// A merchant-supplied, fresh snapshot for the whole fixed public group. An overdue
// edit remains pending until explicitly cleared. Missing is different from empty.
function edits( array $ids, &$revision = null ): ?array {
    try {
        $values = apply_filters( 'offerwatch_settle_snapshot', null, $ids );
    } catch ( \Throwable $e ) {
        return null;
    }
    // One monotonically increasing number accompanies the complete snapshot.
    // Never send the counter to a customer or accept a missing one as stable.
    if ( ! is_array( $values ) || ! is_int( $values['_rev'] ?? null ) || $values['_rev'] < 1 ) {
        return null;
    }
    $revision = $values['_rev'];
    unset( $values['_rev'] );
    if ( count( $values ) > count( $ids ) ) {
        return null;
    }
    foreach ( $values as $id => $until ) {
        if ( ! in_array( $id, $ids, true ) || ! is_int( $until ) || $until < 1 || $until > 9999999999999 ) {
            return null;
        }
    }
    return $values;
}

function publish( $res, array $pending, string $mode, array $ids ): void {
    $rows = $res->get_data();
    if ( ! is_array( $rows ) || ! array_is_list( $rows ) || count( $rows ) !== count( $ids ) ) {
        return;
    }
    $now = (int) floor( microtime( true ) * 1000 );
    foreach ( $rows as $i => $row ) {
        $id = $row['id'] ?? null;
        $key = array_search( $id, $ids, true );
        if ( false === $key ) {
            return;
        }
        unset( $ids[ $key ] );
        if ( ! isset( $pending[ $id ] ) ) {
            continue;
        }
        $delay = max( 1, min( 1501, $pending[ $id ] - $now ) );
        if ( 'html' === $mode ) {
            if ( ! is_string( $row['price_html'] ?? null ) || str_contains( $row['price_html'], 'ow-settle' ) ) {
                return;
            }
            $rows[ $i ]['price_html'] .= '<small class="ow-settle">포장비 변경까지 약 ' . $delay . '밀리초</small>';
        } else {
            $ext = $row['extensions'] ?? null;
            if ( ! ( is_array( $ext ) || $ext instanceof \stdClass ) || array_key_exists( KEY, (array) $ext ) ) {
                return;
            }
            $rows[ $i ]['extensions'] = (object) ( (array) $ext + [ KEY => [ 'wait_ms' => $delay ] ] );
        }
    }
    $res->set_data( $rows );
}

add_filter( 'rest_request_before_callbacks', static function ( $result, $handler, $request ) {
    if ( null !== $result || ! defined( 'OFFERWATCH_SETTLE' ) ||
        ! in_array( OFFERWATCH_SETTLE, [ 'html', 'data', 'guard' ], true ) ||
        ! function_exists( 'OfferWatch\SelectPanel\group' ) ||
        'GET' !== $request->get_method() || ! ( $ids = group() ) ) {
        return $result;
    }
    $list = '/wc/store/v1/products' === $request->get_route();
    $nonce = $list ? null : requested( $request );
    if ( ! $list && ( 'guard' !== OFFERWATCH_SETTLE || null === $nonce ) ) {
        return $result;
    }
    $revision = null;
    $clear = ! $list && [] === edits( $ids, $revision );
    $finish = static function ( $res, $handler, $current ) use ( &$finish, $request, $list, $ids, $clear, $nonce, $revision ) {
        if ( $request !== $current ) {
            return $res;
        }
        remove_filter( 'rest_request_after_callbacks', $finish, PHP_INT_MAX );
        if ( ! $res instanceof \WP_REST_Response || 200 !== $res->get_status() ||
            'GET' !== $current->get_method() || group() !== $ids ) {
            return $res;
        }
        if ( $list ) {
            if ( '/wc/store/v1/products' !== $current->get_route() ) {
                return $res;
            }
            $pending = edits( $ids );
            if ( $pending ) {
                publish( $res, $pending, OFFERWATCH_SETTLE, $ids );
            }
        } else {
            $data = $res->get_data();
            $headers = $res->get_headers();
            $lookup = array_change_key_case( $headers, CASE_LOWER );
            if ( ! is_array( $data ) || requested( $current ) !== $nonce ||
                count( $lookup ) !== count( $headers ) ||
                ( $lookup['x-offerwatch-packing'] ?? null ) !== $nonce ||
                ( $lookup['x-offerwatch-rates'] ?? null ) !== $nonce ) {
                return $res;
            }
            $ext = (array) ( $data['extensions'] ?? [] );
            $panel = (array) ( $ext['offerwatch-packing'] ?? [] );
            if ( is_array( $panel['offers'] ?? null ) && array_is_list( $panel['offers'] ) &&
                ! array_key_exists( KEY, $ext ) ) {
                $after = edits( $ids, $end_revision );
                $data['extensions'] = (object) ( $ext + [ KEY => [ 'clear' => $clear && [] === $after && $revision === $end_revision ] ] );
                $res->set_data( $data );
            }
        }
        return $res;
    };
    add_filter( 'rest_request_after_callbacks', $finish, PHP_INT_MAX, 3 );
    return $result;
}, 40, 3 );
