<?php
/**
 * Plugin Name: OfferWatch Packing – Local trial
 * Description: Read a merchant-provided packing amount beside a sale and in a guest cart. Never adds charges.
 * Version: 0.1.0
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-next
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Packing;

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartSchema;
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;
use function OfferWatch\NextSale\evidence;

defined( 'ABSPATH' ) || exit;

function group(): array {
    if ( 'local' !== wp_get_environment_type() || is_multisite() ||
        ! defined( 'OFFERWATCH_PACKING' ) || ! is_array( OFFERWATCH_PACKING ) ||
        ! array_is_list( OFFERWATCH_PACKING ) || count( OFFERWATCH_PACKING ) > 10 ||
        get_current_user_id() || ! function_exists( 'OfferWatch\NextSale\evidence' ) ) {
        return [];
    }
    $ids = [];
    foreach ( OFFERWATCH_PACKING as $id ) {
        if ( ! is_int( $id ) || $id < 1 || in_array( $id, $ids, true ) ) {
            return [];
        }
        $ids[] = $id;
    }
    return $ids;
}

// The merchant must opt in and supply the same amount as for one guest item.
// null is unavailable. No price rules, internal classes or customer data are exported.
function row( $product, &$unknown = null ): array {
    if ( ! $product instanceof \WC_Product || ! in_array( $product->get_id(), group(), true ) ) {
        return [];
    }
    $offer = evidence( $product );
    if ( ! $offer ) {
        return [];
    }
    $fee = apply_filters( 'offerwatch_packing_krw', null, $product );
    if ( ! is_int( $fee ) || $fee < 0 || $fee >= 1000000000000 ) {
        $unknown = true;
        return [];
    }
    return $offer + [ 'packing' => $fee ];
}

function panel(): array {
    $ids = group();
    if ( ! $ids ) {
        return [];
    }
    $rows = [];
    foreach ( $ids as $id ) {
        $unknown = false;
        $entry = row( wc_get_product( $id ), $unknown );
        if ( $unknown ) {
            // A missing fee cannot be treated as proof that no new sale exists.
            return [];
        }
        if ( $entry ) {
            $rows[] = $entry;
        }
    }
    return [ 'offers' => $rows ];
}

add_filter( 'woocommerce_get_price_html', static function ( $html, $p ) {
    $r = row( $p );
    if ( $r ) {
        $html .= '<small class="ow-pack">비회원 1개 포장비 ' . number_format( $r['packing'], 0, '.', ',' ) . '원</small>';
    }
    return $html;
}, 21, 2 );

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( 'local' !== wp_get_environment_type() || ! defined( 'OFFERWATCH_PACKING' ) ||
        ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    foreach ( [ ProductSchema::IDENTIFIER, CartSchema::IDENTIFIER ] as $endpoint ) {
        woocommerce_store_api_register_endpoint_data( [
            'endpoint' => $endpoint,
            'namespace' => 'offerwatch-packing',
            'data_callback' => static function ( $product = null ) use ( $endpoint ) {
                if ( CartSchema::IDENTIFIER === $endpoint ) {
                    return panel();
                }
                $r = row( $product );
                return $r ? [ 'packing' => $r['packing'] ] : [];
            },
            'schema_callback' => static function () use ( $endpoint ) {
                $read = [ 'readonly' => true, 'context' => [ 'view' ] ];
                if ( CartSchema::IDENTIFIER === $endpoint ) {
                    return [ 'offers' => $read + [ 'type' => 'array', 'items' => [ 'type' => 'object' ] ] ];
                }
                return [ 'packing' => $read + [ 'type' => 'integer' ] ];
            },
            'schema_type' => ARRAY_A,
        ] );
    }
} );
