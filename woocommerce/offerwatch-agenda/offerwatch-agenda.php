<?php
/**
 * Plugin Name: OfferWatch Agenda – Local trial
 * Description: Read the existing WooCommerce schedule for selected simple products. No additional jobs or writes.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Agenda;

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartItemSchema;
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

defined( 'ABSPATH' ) || exit;

function allowed( $p ): bool {
    if ( 'local' !== wp_get_environment_type() || is_multisite()
        || ! defined( 'OFFERWATCH_AGENDA' ) || ! is_array( OFFERWATCH_AGENDA )
        || ! ( $p instanceof \WC_Product ) || ! $p->is_type( 'simple' )
        || ! $p->get_id() || ! in_array( $p->get_id(), OFFERWATCH_AGENDA, true )
        || get_current_user_id() || 'yes' === get_option( 'woocommerce_coming_soon' )
        || 'KRW' !== get_woocommerce_currency() || 0 !== wc_get_price_decimals()
        || '0' === $p->get_sku()
        || ! preg_match( '/^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/D', $p->get_sku() ) ) {
        return false;
    }
    $post = get_post( $p->get_id() );
    return $post && 'publish' === $post->post_status && '' === $post->post_password
        && 'visible' === $p->get_catalog_visibility() && $p->is_visible()
        && $p->is_purchasable() && $p->is_in_stock() && $p->has_enough_stock( 1 )
        && ! $p->is_on_backorder( 1 );
}

/** Only a check time. No price, deadline, callback or user data in the hint. */
function hint( $p ): array {
    if ( ! allowed( $p ) || $p->is_on_sale() || $p->get_price() !== $p->get_regular_price() ) {
        return [];
    }
    $at = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $end = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    $unit = $p->get_sale_price( 'edit' );
    if ( ! $at || ! $end || $at <= time() || $end <= $at
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $unit ) || (int) $unit >= (int) $p->get_price() ) {
        return [];
    }
    return [ 'check_at' => $at ];
}

/** Only the live cart may expose the current interval through this extension. */
function line( $item ): array {
    $p = $item['data'] ?? null;
    if ( 1 !== ( $item['quantity'] ?? null ) || ! allowed( $p ) ) {
        return [];
    }
    $start = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $end = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    $price = $p->get_price();
    $read = time();
    if ( ! $start || ! $end || $start > $read || $read >= $end || ! $p->is_on_sale()
        || $p->get_sale_price( 'edit' ) !== $price || (int) $price >= (int) $p->get_regular_price()
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $price ) ) {
        return [];
    }
    return [
        'product' => $p->get_id(), 'sku' => $p->get_sku(), 'unit' => (int) $price,
        'start' => $start, 'end' => $end, 'read' => $read,
    ];
}

add_filter( 'woocommerce_get_price_html', static function ( $html, $p ) {
    $hint = hint( $p );
    if ( $hint ) {
        $when = gmdate( 'Y-m-d\TH:i:s\Z', $hint['check_at'] );
        $html .= ' <time class="offerwatch-agenda" datetime="' . esc_attr( $when ) . '">Next price check ' . esc_html( $when ) . '</time>';
    }
    return $html;
}, 20, 2 );

// Optional in-process wake-up for a trusted host. No network call or customer identifiers.
add_action( 'wc_product_start_scheduled_sale', static function ( $id ) {
    if ( 'local' !== wp_get_environment_type() || ! defined( 'OFFERWATCH_AGENDA' )
        || ! is_array( OFFERWATCH_AGENDA ) || ! in_array( (int) $id, OFFERWATCH_AGENDA, true ) ) {
        return;
    }
    $offer = line( [ 'quantity' => 1, 'data' => wc_get_product( (int) $id ) ] );
    if ( $offer ) {
        do_action( 'offerwatch_agenda_active', array_intersect_key( $offer, array_flip( [ 'product', 'sku', 'read' ] ) ) );
    }
}, 99 );

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( 'local' !== wp_get_environment_type() || ! defined( 'OFFERWATCH_AGENDA' )
        || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    foreach ( [ ProductSchema::IDENTIFIER, CartItemSchema::IDENTIFIER ] as $endpoint ) {
        $public = ProductSchema::IDENTIFIER === $endpoint;
        woocommerce_store_api_register_endpoint_data( [
            'endpoint' => $endpoint, 'namespace' => 'offerwatch-agenda',
            'data_callback' => __NAMESPACE__ . ( $public ? '\\hint' : '\\line' ),
            'schema_callback' => static function () use ( $public ) {
                $schema = [];
                $names = $public ? [ 'check_at' ] : [ 'product', 'sku', 'unit', 'start', 'end', 'read' ];
                foreach ( $names as $name ) {
                    $schema[ $name ] = [
                        'type' => 'sku' === $name ? 'string' : 'integer',
                        'readonly' => true, 'context' => [ 'view' ],
                    ];
                }
                return $schema;
            },
            'schema_type' => ARRAY_A,
        ] );
    }
} );
