<?php
/**
 * Plugin Name: OfferWatch Wire – Staging sale observer
 * Description: Compare one simple product's update with its price metadata at shutdown. Requires explicit local or staging opt-in.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

if ( ! defined( 'ABSPATH' ) || ! defined( 'WP_ENVIRONMENT_TYPE' )
    || ! in_array( WP_ENVIRONMENT_TYPE, [ 'local', 'staging' ], true )
    || ! defined( 'OFFERWATCH_WIRE_PRODUCT' ) || ! is_int( OFFERWATCH_WIRE_PRODUCT )
    || OFFERWATCH_WIRE_PRODUCT < 1 || is_multisite()
    || wp_get_environment_type() !== WP_ENVIRONMENT_TYPE ) {
    return;
}

( static function ( int $target ) {
    // Compare decimal strings without floating-point conversion. Keep no history.
    $decimal = static function ( $raw ): ?string {
        if ( ! is_string( $raw ) || ! preg_match( '/^[0-9]+(?:\.[0-9]+)?$/D', $raw ) ) {
            return null;
        }
        [ $whole, $fraction ] = array_pad( explode( '.', $raw ), 2, '' );
        return ( ltrim( $whole, '0' ) ?: '0' ) . '.' . rtrim( $fraction, '0' );
    };
    $compare = static function ( ?string $price ) use ( $decimal, $target ): string {
        try {
            $rows = get_post_meta( $target, '_price', false );
            $stored = is_array( $rows ) && 1 === count( $rows ) ? $decimal( reset( $rows ) ) : null;
            if ( null !== $price && null !== $stored ) {
                return $price === $stored ? 'match' : 'mismatch';
            }
        } catch ( Throwable $ignored ) {
            // An unavailable or ambiguous value must not count as a match.
        }
        return 'unknown';
    };
    $counts = [
        'format' => 'offerwatch-wire-1', 'updates' => 0, 'starts' => 0, 'ends' => 0,
        'differed' => 0, 'unknown' => 0,
    ];
    $last = null;

    add_action( 'woocommerce_update_product', static function ( $id, $product = null ) use ( $target, $decimal, $compare, &$counts, &$last ) {
        if ( $id !== $target || ! ( $product instanceof WC_Product_Simple )
            || $product->get_id() !== $target || ! $product->is_type( 'simple' ) ) {
            return;
        }
        ++$counts['updates'];
        $counts['starts'] += (int) doing_action( 'wc_product_start_scheduled_sale' );
        $counts['ends'] += (int) doing_action( 'wc_product_end_scheduled_sale' );
        try {
            $last = $decimal( $product->get_price( 'edit' ) );
        } catch ( Throwable $ignored ) {
            $last = null;
        }
        $state = $compare( $last );
        $counts['differed'] += (int) ( 'mismatch' === $state );
        $counts['unknown'] += (int) ( 'unknown' === $state );
    }, 100, 2 );

    add_action( 'shutdown', static function () use ( $compare, &$counts, &$last ) {
        if ( ! $counts['updates'] ) {
            return;
        }
        $report = $counts + [ 'final' => $compare( $last ) ];
        $last = null;
        $counts['updates'] = 0;
        do_action( 'offerwatch_wire_probe', $report );
        if ( 'cli' === PHP_SAPI && defined( 'WP_CLI' ) && WP_CLI && defined( 'STDERR' ) ) {
            fwrite( STDERR, json_encode( $report ) . PHP_EOL );
        }
    }, PHP_INT_MAX );
} )( OFFERWATCH_WIRE_PRODUCT );
