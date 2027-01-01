<?php
/** Trigger the existing local, coalesced hint on changes to zone routing. */
namespace OfferWatch\Tag;
defined( 'ABSPATH' ) || exit;

function route_dirty(): void {
    if ( allowed() && true === ( OFFERWATCH_TAG['route'] ?? false )
        && 1 === count( OFFERWATCH_TAG['items'] ) ) {
        tap_mark( array_key_first( OFFERWATCH_TAG['items'] ) );
    }
}
foreach ( [
    'woocommerce_after_shipping_zone_object_save',
    'woocommerce_delete_shipping_zone', 'woocommerce_delete_shipping_zone_method',
    'woocommerce_shipping_zone_method_added', 'woocommerce_shipping_zone_method_deleted',
    'woocommerce_shipping_zone_method_status_toggled',
] as $route_hook ) {
    add_action( $route_hook, __NAMESPACE__ . '\\route_dirty', 10, 0 );
}
unset( $route_hook );
add_action( 'woocommerce_update_non_option_setting', static function ( $key ) {
    if ( 'zone_methods_order' === $key ) {
        route_dirty();
    }
} );
