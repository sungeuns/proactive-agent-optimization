<?php
/**
 * Plugin Name: OfferWatch Evening Public – Local trial
 * Description: Show the active sale window on selected public guest products. Off by default.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-window, offerwatch-evening
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\EveningPublic;

use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;
use OfferWatch\Evening;
use OfferWatch\Window;

defined( 'ABSPATH' ) || exit;

function enabled(): bool {
    return 'local' === wp_get_environment_type() && ! is_multisite()
        && defined( 'OFFERWATCH_EVENING_PUBLIC' ) && is_array( OFFERWATCH_EVENING_PUBLIC )
        && defined( 'OFFERWATCH_EVENING' ) && is_array( OFFERWATCH_EVENING )
        && defined( 'OFFERWATCH_WINDOW' ) && is_array( OFFERWATCH_WINDOW )
        && OFFERWATCH_EVENING_PUBLIC && OFFERWATCH_EVENING && OFFERWATCH_WINDOW;
}

/** A missing or stale opening is silent. Do not substitute a planned price or the last observation. */
function evidence( $p ): array {
    if ( ! enabled() || ! function_exists( 'OfferWatch\Evening\sale' ) || ! function_exists( 'OfferWatch\Window\label' )
        || get_current_user_id() || is_admin() || 'yes' === get_option( 'woocommerce_coming_soon' )
        || 'KRW' !== get_woocommerce_currency() || 0 !== wc_get_price_decimals()
        || ! ( $p instanceof \WC_Product ) || ! $p->is_type( 'simple' ) ) {
        return [];
    }
    $id = $p->get_id();
    if ( ! $id || ! in_array( $id, OFFERWATCH_EVENING_PUBLIC, true ) || ! in_array( $id, OFFERWATCH_EVENING, true )
        || null === Window\label( $id ) ) {
        return [];
    }
    try {
        $sale = Evening\sale( $p, true );
        $read = time();
        if ( ! $sale || $sale['start'] > $read || $read >= $sale['end'] ) {
            return [];
        }
        return [
            'instance' => $sale['instance'], 'start' => $sale['start'], 'end' => $sale['end'], 'read' => $read,
        ];
    } catch ( \Throwable $ignored ) {
        return [];
    }
}

add_filter( 'woocommerce_get_price_html', static function ( $html, $p ) {
    if ( ! is_string( $html ) || '' === $html || str_contains( $html, 'class="offerwatch-evening"' ) ) {
        return $html;
    }
    $row = evidence( $p );
    if ( ! $row ) {
        return $html;
    }
    return $html . ' <time class="offerwatch-evening" datetime="' . esc_attr( gmdate( 'Y-m-d\TH:i:s\Z', $row['end'] ) )
        . '" data-instance="' . esc_attr( $row['instance'] ) . '" data-start="' . esc_attr( (string) $row['start'] )
        . '" data-end="' . esc_attr( (string) $row['end'] ) . '" data-read="' . esc_attr( (string) $row['read'] )
        . '">Sale ends ' . esc_html( gmdate( 'Y-m-d H:i:s', $row['end'] ) ) . ' UTC</time>';
}, 30, 2 );

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( ! enabled() || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint' => ProductSchema::IDENTIFIER,
        'namespace' => 'offerwatch-evening',
        'data_callback' => __NAMESPACE__ . '\\evidence',
        'schema_callback' => static function () {
            $fields = [];
            foreach ( [ 'instance', 'start', 'end', 'read' ] as $name ) {
                $fields[ $name ] = [
                    'type' => 'instance' === $name ? 'string' : 'integer', 'readonly' => true, 'context' => [ 'view' ],
                ];
            }
            return $fields;
        },
        'schema_type' => ARRAY_A,
    ] );
} );
