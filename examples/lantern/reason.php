<?php
// Local lab only. This optional disclosure is separate from the timing opt-in.
namespace OfferWatch\Lantern;
defined( 'ABSPATH' ) || exit;

function reason_for_last( array $body, string $timing, array $consent ): ?string {
    if ( 'cli' !== PHP_SAPI || 'local' !== wp_get_environment_type()
        || ! defined( 'WP_HTTP_BLOCK_EXTERNAL' ) || ! WP_HTTP_BLOCK_EXTERNAL || ! enabled()
        || true !== ( $consent['publish'] ?? false )
        || OFFERWATCH_LANTERN['coupon_id'] !== ( $consent['coupon_id'] ?? null )
        || OFFERWATCH_LANTERN['label'] !== ( $consent['label'] ?? null )
        || $body['label'] !== $consent['label'] ) {
        return null;
    }
    $observation = json_decode( $timing, true, 16, JSON_THROW_ON_ERROR );
    if ( true !== ( $observation['last'] ?? null ) || $body['check'] !== $observation['check']
        || $body['label'] !== $observation['label'] || $body['read'] !== $observation['read']
        || $observation['until'] > $body['until'] || $observation['until'] <= time() ) {
        return null;
    }
    $coupon = coupon();
    if ( ! $coupon || $coupon->get_id() !== $consent['coupon_id'] || ! $coupon->get_usage_limit() ) {
        return null;
    }
    $held = $coupon->get_data_store()->get_tentative_usage_count( $coupon->get_id() );
    if ( ! ctype_digit( (string) $held )
        || 1 !== $coupon->get_usage_limit() - $coupon->get_usage_count() - (int) $held ) {
        return null;
    }
    // The same-response tag is not authorization, identity or a reservation.
    $json = wp_json_encode( [
        'check' => $body['check'], 'held' => (int) $held > 0,
    ] );
    return $json && false === stripos( $json, $coupon->get_code() ) ? $json : null;
}
