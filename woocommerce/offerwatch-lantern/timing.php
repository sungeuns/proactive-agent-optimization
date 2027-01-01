<?php
// Optional, separate public consent for exact end and one-use indicator.
// GPL-2.0-or-later. Same local-only route as Lantern. No extra public queries.
namespace OfferWatch\Lantern;

defined( 'ABSPATH' ) || exit;

function timing( array $body ): ?array {
    if ( ! defined( 'OFFERWATCH_TIMING' ) || ! is_array( OFFERWATCH_TIMING ) || ! enabled() ) {
        return null;
    }
    $cfg = OFFERWATCH_TIMING;
    if ( ! is_bool( $cfg['expires'] ?? null ) || ! is_bool( $cfg['last'] ?? null )
        || ( ! $cfg['expires'] && ! $cfg['last'] )
        || ! is_int( $cfg['seconds'] ?? null ) || $cfg['seconds'] < 1 || $cfg['seconds'] > 10
        || ( $cfg['label'] ?? null ) !== $body['label'] || $cfg['label'] !== OFFERWATCH_LANTERN['label']
        || ( $cfg['coupon_id'] ?? null ) !== OFFERWATCH_LANTERN['coupon_id'] ) {
        return null;
    }
    $c = coupon();
    if ( ! $c ) {
        return null;
    }
    $last = null;
    $limit = $c->get_usage_limit();
    if ( $cfg['last'] ) {
        $last = false;
        if ( $limit ) {
            $held = $c->get_data_store()->get_tentative_usage_count( $c->get_id() );
            if ( ! ctype_digit( (string) $held ) ) {
                return null;
            }
            $remaining = $limit - $c->get_usage_count() - (int) $held;
            if ( $remaining <= 0 ) {
                return null;
            }
            $last = 1 === $remaining;
        }
    }
    $date = $c->get_date_expires();
    $expires = $cfg['expires'] && $date ? $date->getTimestamp() : null;
    $until = min( $body['until'], $body['read'] + $cfg['seconds'] );
    if ( $until <= time() || ( null !== $expires && ( $expires <= time() || $expires > 9999999999 ) ) ) {
        return null;
    }
    return [
        'label' => $body['label'], 'check' => $body['check'], 'read' => $body['read'],
        'until' => $until, 'expires' => $expires, 'last' => $last,
    ];
}

function timing_span( array $data ): string {
    return sprintf(
        '<span data-label="%s" data-check="%s" data-read="%d" data-until="%d" data-expires="%s" data-last="%s">offer</span>',
        esc_attr( $data['label'] ), esc_attr( $data['check'] ), $data['read'], $data['until'],
        null === $data['expires'] ? 'none' : (string) (int) $data['expires'],
        null === $data['last'] ? 'unknown' : ( $data['last'] ? 'yes' : 'no' )
    );
}

add_filter( 'rest_request_after_callbacks', static function ( $response, $handler, $request ) {
    if ( ROUTE !== $request->get_route() || 'GET' !== $request->get_method()
        || ! ( $response instanceof \WP_REST_Response ) || 200 !== $response->get_status()
        || ( $handler['callback'] ?? null ) !== __NAMESPACE__ . '\\serve' ) {
        return $response;
    }
    try {
        $data = timing( $response->get_data() );
        if ( $data ) {
            $value = wp_json_encode( $data, JSON_UNESCAPED_SLASHES );
            $coupon = coupon();
            if ( $coupon && $value && false === stripos( $value, $coupon->get_code() ) ) {
                $response->header( 'X-OfferWatch-Timing', $value );
            }
        }
    } catch ( \Throwable $e ) {
        // Absence of this optional header never authorizes an early check.
    }
    return $response;
}, 10, 3 );
