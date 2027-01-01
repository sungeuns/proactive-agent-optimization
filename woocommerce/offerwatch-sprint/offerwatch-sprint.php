<?php
/**
 * Plugin Name: OfferWatch Sprint (local trials)
 * Description: Confirm a shipping rate recalculation on an opt-in guest Store API request.
 * Version: 0.1.0
 */
defined( 'ABSPATH' ) || exit;
if ( 'local' !== wp_get_environment_type() ) {
    return;
}

// One temporary package key per request. Do not flush the shared shipping cache.
add_filter( 'rest_request_before_callbacks', static function ( $result, $handler, $request ) {
    $nonce = $request->get_header( 'X-OfferWatch-Check' );
    if ( null !== $result || 'GET' !== $request->get_method() ||
        '/wc/store/v1/cart' !== $request->get_route() || get_current_user_id() ||
        ! $request->get_header( 'Cart-Token' ) || ! is_string( $nonce ) ||
        ! preg_match( '/\A[a-f0-9]{32}\z/', $nonce ) ) {
        return $result;
    }
    $tag = static function ( $packages ) use ( $nonce ) {
        if ( 1 === count( $packages ) && isset( $packages[0] ) ) {
            $packages[0]['offerwatch_check'] = $nonce;
        }
        return $packages;
    };
    $observed = [];
    $see = static function ( $rates, $package ) use ( $nonce, &$observed ) {
        if ( ( $package['offerwatch_check'] ?? null ) === $nonce && is_array( $rates ) ) {
            $observed = [];
            foreach ( $rates as $rate ) {
                if ( $rate instanceof WC_Shipping_Rate ) {
                    $observed[ $rate->get_id() ] = (string) $rate->get_cost();
                }
            }
        }
        return $rates;
    };
    add_filter( 'woocommerce_cart_shipping_packages', $tag, PHP_INT_MAX );
    add_filter( 'woocommerce_package_rates', $see, PHP_INT_MAX, 2 );
    $finish = static function ( $response, $handler, $current ) use ( &$finish, $request, $tag, $see, $nonce, &$observed ) {
        if ( $current !== $request ) {
            return $response;
        }
        remove_filter( 'woocommerce_cart_shipping_packages', $tag, PHP_INT_MAX );
        remove_filter( 'woocommerce_package_rates', $see, PHP_INT_MAX );
        remove_filter( 'rest_request_after_callbacks', $finish, PHP_INT_MAX );
        if ( ! $observed || get_current_user_id() || ! $response instanceof WP_REST_Response ||
            200 !== $response->get_status() ) {
            return $response;
        }
        $data = $response->get_data();
        $packages = $data['shipping_rates'] ?? [];
        if ( 1 !== count( $packages ) || ! empty( $data['errors'] ) ) {
            return $response;
        }
        foreach ( $packages[0]['shipping_rates'] ?? [] as $rate ) {
            $cost = $observed[ $rate['rate_id'] ] ?? null;
            if ( true === $rate['selected'] && 'KRW' === $rate['currency_code'] &&
                0 === $rate['currency_minor_unit'] && $cost === $rate['price'] ) {
                $response->header( 'X-OfferWatch-Rates', $nonce );
                $response->header( 'Cache-Control', 'private, no-store' );
            }
        }
        return $response;
    };
    add_filter( 'rest_request_after_callbacks', $finish, PHP_INT_MAX, 3 );
    return $result;
}, 20, 3 );
