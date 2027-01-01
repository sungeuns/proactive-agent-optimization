<?php
/**
 * Plugin Name: OfferWatch Window – Local trial
 * Description: Include the current public sale window with an opted-in guest cart line.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Window;

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartItemSchema;

defined( 'ABSPATH' ) || exit;

const INSTANCE = '_offerwatch_window_instance';

function label( int $id ): ?string {
    if ( 'local' !== wp_get_environment_type() || is_multisite()
        || ! defined( 'OFFERWATCH_WINDOW' ) || ! is_array( OFFERWATCH_WINDOW ) ) {
        return null;
    }
    $tag = OFFERWATCH_WINDOW[ $id ] ?? null;
    return is_string( $tag ) && preg_match( '/^[a-z0-9][a-z0-9-]{0,39}$/D', $tag ) ? $tag : null;
}

/** Lifecycle evidence from standard Woo saves. An end-only correction keeps its identity. */
add_action( 'woocommerce_before_product_object_save', static function ( $p ) {
    if ( ! $p->is_type( 'simple' ) || ! $p->get_id() || null === label( $p->get_id() ) ) {
        return;
    }
    $from = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $to = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    if ( '' === $p->get_sale_price( 'edit' ) || ! $from || ! $to || $to <= time() || $from >= $to ) {
        $p->delete_meta_data( INSTANCE );
        return;
    }
    $previous = (int) get_post_meta( $p->get_id(), '_sale_price_dates_to', true );
    if ( $previous <= time() || $from !== (int) get_post_meta( $p->get_id(), '_sale_price_dates_from', true )
        || ! wp_is_uuid( $p->get_meta( INSTANCE, true, 'edit' ), 4 ) ) {
        $p->update_meta_data( INSTANCE, wp_generate_uuid4() );
    }
} );

/** Public labels, never coupon codes, secrets, or customer information. */
function window( $line ): array {
    $token = $_SERVER['HTTP_X_OFFERWATCH_CHECK'] ?? '';
    $p = $line['data'] ?? null;
    if ( ! is_string( $token ) || ! preg_match( '/^[0-9a-f]{32}$/D', $token )
        || ! ( $p instanceof \WC_Product ) || ! $p->is_type( 'simple' )
        || 1 !== ( $line['quantity'] ?? null ) || 0 !== get_current_user_id()
        || 'yes' === get_option( 'woocommerce_coming_soon' )
        || 'KRW' !== get_woocommerce_currency() || 0 !== wc_get_price_decimals() ) {
        return [];
    }
    $id = $p->get_id();
    $tag = label( $id );
    $instance = $p->get_meta( INSTANCE, true, 'edit' );
    if ( null === $tag || ! wp_is_uuid( $instance, 4 ) ) {
        return [];
    }
    $post = get_post( $id );
    if ( ! $post || 'product' !== $post->post_type || 'publish' !== $post->post_status
        || '' !== $post->post_password || 'visible' !== $p->get_catalog_visibility()
        || ! $p->is_visible() || ! $p->is_purchasable() || ! $p->is_in_stock()
        || ! $p->has_enough_stock( 1 ) || $p->is_on_backorder( 1 )
        || ! $p->is_on_sale() || $p->get_sale_price() !== $p->get_price()
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $p->get_price() ) ) {
        return [];
    }
    $from = $p->get_date_on_sale_from()?->getTimestamp();
    $to   = $p->get_date_on_sale_to()?->getTimestamp();
    $now  = time();
    if ( ! $from || ! $to || $from > $now || $to <= $now ) {
        return [];
    }
    return [
        'campaign' => $tag,
        'instance' => $instance,
        'from' => $from,
        'until' => $to,
        'read' => $now,
        'check' => $token,
    ];
}

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( 'local' !== wp_get_environment_type() || is_multisite()
        || ! defined( 'OFFERWATCH_WINDOW' ) || ! is_array( OFFERWATCH_WINDOW )
        || ! OFFERWATCH_WINDOW || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint' => CartItemSchema::IDENTIFIER,
        'namespace' => 'offerwatch-window',
        'data_callback' => __NAMESPACE__ . '\\window',
        'schema_callback' => static function () {
            $fields = [];
            foreach ( [ 'campaign', 'instance', 'from', 'until', 'read', 'check' ] as $key ) {
                $fields[ $key ] = [
                    'type' => in_array( $key, [ 'campaign', 'instance', 'check' ], true ) ? 'string' : 'integer',
                    'readonly' => true,
                    'context' => [ 'view' ],
                ];
            }
            return $fields;
        },
        'schema_type' => ARRAY_A,
    ] );
} );
