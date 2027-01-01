<?php
// Internal probes for disposable stores only. This file is never installed on a site.
if ( PHP_SAPI !== 'cli' || ! defined( 'ABSPATH' ) || ! WP_HTTP_BLOCK_EXTERNAL
    || ! DISABLE_WP_CRON || WP_HOME !== 'http://offerwatch.invalid' || $role !== 'firstinbox'
    || ( ! defined( 'OW_FIRSTSTOCK_LAB' ) && ! defined( 'OW_FIRSTFLEET_LAB' ) ) ) exit(1);

if ( $op === 'products' ) {
    $req = new WP_REST_Request( 'GET', '/wc/store/v1/products' );
    $req->set_query_params( [ 'orderby' => 'id', 'order' => 'asc', 'per_page' => 100 ] );
    $server = rest_get_server();
    $res = apply_filters( 'rest_post_dispatch', rest_do_request( $req ), $server, $req );
    ib_ok( $res->get_status() === 200 && ! get_current_user_id() );
    $body = wp_json_encode( $server->response_to_data( $res, false ), JSON_THROW_ON_ERROR );
    $items = json_decode( $body, true, 64, JSON_THROW_ON_ERROR );
    ib_ok( array_column( $items, 'id' ) === get_option( 'ow_ib_ids' ) );
    $out = [];
    foreach ( $items as $i => $item ) {
        ib_ok( $item['sku'] === 'INBOX-' . $i && $item['on_sale'] && ! $item['is_on_backorder']
            && $item['prices']['currency_code'] === 'KRW' && $item['prices']['currency_minor_unit'] === 0 );
        $out[] = [ (int) $item['prices']['price'], $item['is_in_stock'] ];
    }
    ow_reply( [ 200, strlen( $body ), $out ] );
}
if ( $op === 'alter' && defined( 'OW_FIRSTSTOCK_LAB' ) ) {
    $id = get_option( 'ow_ib_ids' )[0];
    $p = wc_get_product( $id );
    switch ( $input['kind'] ) {
        case 'price':
            $p->set_sale_price( '94500' );
            $p->set_price( '94500' );
            ib_ok( $p->save() === $id );
            ib_shipping( 110000, 5500 );
            break;
        case 'stock':
            $p->set_stock_status( 'outofstock' );
            ib_ok( $p->save() === $id );
            break;
        case 'profile':
            ib_shipping( 109000, 5000 );
            break;
        default:
            ib_ok( false );
    }
    ow_reply( [] );
}
