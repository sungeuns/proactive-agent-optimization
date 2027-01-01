<?php
/**
 * Plugin Name: OfferWatch Allowance – Local trial
 * Description: Add a one-item KRW free-shipping cutoff to explicitly approved Delivery estimates.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-delivery
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Allowance;

use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;
use OfferWatch\Delivery;

defined( 'ABSPATH' ) || exit;

const PROFILE = 'KR-one-fixed-1';
const KEY = 'offerwatch-allowance';

function enabled(): bool {
    return defined( 'OFFERWATCH_ALLOWANCE' ) && PROFILE === OFFERWATCH_ALLOWANCE
        && function_exists( 'OfferWatch\Delivery\allowed' ) && Delivery\allowed()
        && function_exists( 'OfferWatch\Delivery\tariff' )
        && function_exists( 'OfferWatch\Delivery\estimate' );
}

/** Only the Delivery profile's single KR zone and non-taxable flat fee.
 * The operator additionally rules out free-shipping coupons and custom rates.
 * No coupon is looked up, accepted, or echoed.
 */
function data( $product ): array {
    if ( ! enabled() || ! empty( $_COOKIE ) || ! empty( $_SERVER['HTTP_AUTHORIZATION'] )
        || ! empty( $_SERVER['HTTP_CART_TOKEN'] ) || ! empty( $_SERVER['HTTP_NONCE'] )
        || ! empty( $_SERVER['HTTP_X_WP_NONCE'] ) ) {
        return [];
    }
    $base = Delivery\estimate( $product );
    if ( ! $base ) {
        return [];
    }
    $fees = Delivery\tariff();
    if ( ! $fees || ! is_int( $fees[0] ) || ! is_int( $fees[1] ) ) {
        return [];
    }
    [ $flat, $minimum ] = $fees;
    $zones = \WC_Shipping_Zones::get_zones();
    if ( count( $zones ) !== 1 ) {
        return [];
    }
    $zone = new \WC_Shipping_Zone( reset( $zones )['zone_id'] );
    $before = null;
    foreach ( $zone->get_shipping_methods( true ) as $method ) {
        if ( get_class( $method ) !== 'WC_Shipping_Free_Shipping' ) {
            continue;
        }
        $settings = get_option( $method->get_instance_option_key() );
        if ( ( $settings['requires'] ?? '' ) !== 'min_amount' ||
            ! in_array( $settings['ignore_discounts'] ?? null, [ 'yes', 'no' ], true ) ||
            (string) $minimum !== ( $settings['min_amount'] ?? null ) ) {
            return [];
        }
        $before = 'yes' === $settings['ignore_discounts'];
    }
    $unit = $base['unit'];
    if ( null === $before || ( $unit >= $minimum ? 0 : $flat ) !== $base['shipping']
        || $flat + $unit > 999999999999 || $base['until'] <= time() ) {
        return [];
    }
    $through = $unit < $minimum ? -1 : ( $before ? $unit : $unit - $minimum );
    return [
        'profile' => PROFILE, 'id' => $base['id'], 'sku' => $base['sku'], 'check' => $base['check'],
        'unit' => $unit, 'shipping' => $base['shipping'], 'flat' => $flat, 'through' => $through,
        'read' => $base['read'], 'until' => min( $base['until'], $base['read'] + 60 ),
    ];
}

function register(): void {
    if ( ! enabled() || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint' => ProductSchema::IDENTIFIER,
        'namespace' => KEY,
        'data_callback' => __NAMESPACE__ . '\data',
        'schema_callback' => static function () {
            $schema = [];
            foreach ( [ 'profile', 'id', 'sku', 'check', 'unit', 'shipping', 'flat', 'through', 'read', 'until' ] as $name ) {
                $schema[ $name ] = [
                    'type' => in_array( $name, [ 'profile', 'sku', 'check' ], true ) ? 'string' : 'integer',
                    'readonly' => true, 'context' => [ 'view' ],
                ];
            }
            return $schema;
        },
        'schema_type' => ARRAY_A,
    ] );
}

if ( did_action( 'woocommerce_blocks_loaded' ) ) {
    register();
} else {
    add_action( 'woocommerce_blocks_loaded', __NAMESPACE__ . '\register' );
}
