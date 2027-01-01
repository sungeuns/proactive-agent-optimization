<?php
// Only loaded by a private copy of optional/woo/bootstrap.php in a disposable lab.
if ( PHP_SAPI !== 'cli' || $role !== 'push' || ! defined( 'OW_PUSH_FIXTURE' ) ) {
    exit( 1 );
}

$loopback = $input['url'];
if ( ! preg_match( '~^http://127\.0\.0\.1:[0-9]{1,5}/webhooks/woocommerce$~D', $loopback ) ) {
    exit( 1 );
}
$slug = 'offerwatch-push/offerwatch-push.php';
if ( $input['op'] === 'setup' ) {
    update_option( 'woocommerce_currency', 'KRW' );
    update_option( 'woocommerce_calc_taxes', 'no' );
    $product = new WC_Product_Simple();
    $product->set_sku( 'Q' );
    $product->set_name( 'Synthetic item' );
    $product->set_status( 'publish' );
    $price = (string) ( $input['price'] ?? 800000 );
    $product->set_regular_price( $price );
    $product->set_price( $price );
    $product->set_stock_status( ( $input['stock'] ?? true ) ? 'instock' : 'outofstock' );
    $product->set_tax_status( 'none' );
    $id = $product->save();
    require_once ABSPATH . 'wp-admin/includes/plugin.php';
    $dest = WP_PLUGIN_DIR . '/' . $slug;
    if ( ! $id || ! mkdir( dirname( $dest ) ) || ! copy( __DIR__ . '/offerwatch-push.php', $dest )
        || is_wp_error( activate_plugin( $slug ) ) || ! is_plugin_active( $slug ) ) {
        exit( 1 );
    }
    ow_reply( [ 'id' => $id ] );
}

// The unmodified production plugin posts to a pinned HTTPS address. Only the
// harness reroutes this one request to a real loopback WordPress HTTP POST.
add_filter( 'pre_http_request', static function ( $blocked, $args, $url ) use ( $loopback ) {
    if ( $args['method'] !== 'POST' || $args['redirection'] !== 0 || ! $args['reject_unsafe_urls'] ) {
        return $blocked;
    }
    if ( $url === OFFERWATCH_WEBHOOK_URL ) {
        return wp_safe_remote_post( $loopback, $args );
    }
    return $url === $loopback ? false : $blocked;
}, PHP_INT_MAX, 3 );
add_filter( 'http_request_host_is_external', static fn( $ok, $host, $url ) => $url === $loopback, 10, 3 );
add_filter( 'http_allowed_safe_ports', static fn( $ports, $host, $url ) =>
    $url === $loopback ? [ (int) wp_parse_url( $url, PHP_URL_PORT ) ] : $ports, 10, 3 );

if ( $input['op'] === 'read' ) {
    $request = new WP_REST_Request( 'GET', '/offerwatch/v1/quote' );
    $request->set_header( 'X-OfferWatch-Token', $input['presented'] );
    $reply = rest_do_request( $request );
    ow_reply( [ 'status' => $reply->get_status(), 'body' => $reply->get_data() ] );
}
if ( $input['op'] === 'set' ) {
    $product = wc_get_product( OFFERWATCH_PRODUCT_ID );
    if ( isset( $input['price'] ) ) {
        $product->set_regular_price( (string) $input['price'] );
        $product->set_price( (string) $input['price'] );
    }
    if ( isset( $input['stock'] ) ) {
        $product->set_stock_status( $input['stock'] ? 'instock' : 'outofstock' );
    }
    ow_reply( [ 'ok' => $product->save() === OFFERWATCH_PRODUCT_ID ] );
}
exit( 1 );
