<?php
/**
 * Plugin Name: OfferWatch Next – Local trial
 * Description: Mark confirmed transitions from regular price to an immediately active sale for opted-in simple products.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\NextSale;

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartItemSchema;
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

defined( 'ABSPATH' ) || exit;

const META = '_offerwatch_next_transition';

function allowed( $p ): bool {
    return 'local' === wp_get_environment_type() && ! is_multisite()
        && defined( 'OFFERWATCH_NEXT' ) && is_array( OFFERWATCH_NEXT )
        && $p instanceof \WC_Product && $p->is_type( 'simple' )
        && $p->get_id() && in_array( $p->get_id(), OFFERWATCH_NEXT, true )
        && 'KRW' === get_woocommerce_currency() && 0 === wc_get_price_decimals();
}

function timed( $p ): bool {
    $from = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $to   = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    $now  = time();
    return $from && $to && $from <= $now && $now < $to && $p->is_on_sale( 'edit' );
}

/** Only a witnessed regular price can open a new interval. Serialize saves per SKU in this trial. */
add_action( 'woocommerce_before_product_object_save', static function ( $p ) {
    if ( ! allowed( $p ) ) {
        return;
    }
    $id = $p->get_id();
    $regular = get_post_meta( $id, '_regular_price', true );
    $price   = get_post_meta( $id, '_price', true );
    $old     = get_post_meta( $id, META, true );
    if ( ! timed( $p ) || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $regular )
        || $p->get_regular_price( 'edit' ) !== $regular
        || get_post_meta( $id, '_sku', true ) !== $p->get_sku( 'edit' ) ) {
        $p->delete_meta_data( META );
        return;
    }
    if ( $regular === $price && '' === get_post_meta( $id, '_sale_price', true ) ) {
        $p->update_meta_data( META, [ 'id' => wp_generate_uuid4(), 'regular_at' => time() ] );
    } elseif ( is_array( $old ) && $price === get_post_meta( $id, '_sale_price', true )
        && (int) $price < (int) $regular ) {
        $p->update_meta_data( META, $old );
    } else {
        $p->delete_meta_data( META );
    }
} );

function evidence( $p ): array {
    if ( ! allowed( $p ) || ! timed( $p ) || get_current_user_id()
        || 'yes' === get_option( 'woocommerce_coming_soon' ) || ! $p->is_visible()
        || ! $p->is_purchasable() || ! $p->is_in_stock() || ! $p->has_enough_stock( 1 )
        || $p->is_on_backorder( 1 ) || 'visible' !== $p->get_catalog_visibility()
        || ! $p->is_on_sale() || $p->get_sale_price() !== $p->get_price()
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $p->get_price() )
        || ! preg_match( '/^[A-Za-z0-9_-]{1,48}$/D', $p->get_sku() ) ) {
        return [];
    }
    $post = get_post( $p->get_id() );
    $old = $p->get_meta( META, true, 'edit' );
    if ( ! $post || 'publish' !== $post->post_status || '' !== $post->post_password
        || ! is_array( $old ) || ! wp_is_uuid( $old['id'] ?? '', 4 )
        || ! is_int( $old['regular_at'] ?? null ) || $old['regular_at'] > time() ) {
        return [];
    }
    return [
        'product' => $p->get_id(),
        'sku' => $p->get_sku(),
        'unit' => (int) $p->get_price(),
        'instance' => $old['id'],
        'regular_at' => $old['regular_at'],
        'end' => $p->get_date_on_sale_to( 'edit' )->getTimestamp(),
        'read' => time(),
    ];
}

add_filter( 'woocommerce_get_price_html', static function ( $html, $p ) {
    $info = evidence( $p );
    if ( $info ) {
        $html .= '<data hidden class="offerwatch-next" value="' . esc_attr( wp_json_encode( $info ) ) . '"></data>';
    }
    return $html;
}, 20, 2 );

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( 'local' !== wp_get_environment_type() || ! defined( 'OFFERWATCH_NEXT' )
        || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    foreach ( [ ProductSchema::IDENTIFIER, CartItemSchema::IDENTIFIER ] as $endpoint ) {
        woocommerce_store_api_register_endpoint_data( [
            'endpoint' => $endpoint,
            'namespace' => 'offerwatch-next',
            'data_callback' => static function ( $value ) use ( $endpoint ) {
                if ( CartItemSchema::IDENTIFIER === $endpoint ) {
                    return 1 === ( $value['quantity'] ?? null ) ? evidence( $value['data'] ?? null ) : [];
                }
                return evidence( $value );
            },
            'schema_callback' => static function () {
                $result = [];
                foreach ( [ 'product','sku','unit','instance','regular_at','end','read' ] as $key ) {
                    $result[ $key ] = [
                        'type' => in_array( $key, [ 'sku', 'instance' ], true ) ? 'string' : 'integer',
                        'readonly' => true, 'context' => [ 'view' ],
                    ];
                }
                return $result;
            },
            'schema_type' => ARRAY_A,
        ] );
    }
} );
