<?php
/**
 * Plugin Name: OfferWatch Prices – Local trial
 * Description: Share a short-lived price list for synthetic WooCommerce products in a local sandbox.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 * Text Domain: offerwatch-prices
 */

namespace OfferWatch\Prices;

defined( 'ABSPATH' ) || exit;

const KEY = 'offerwatch_local_prices_v1';
const ROUTE = '/offerwatch/v1/prices';
const SKU = '/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/D';

function local_store(): bool {
    return 'local' === wp_get_environment_type() && ! is_multisite() && defined( 'WC_VERSION' );
}

function supported(): bool {
    return local_store() && 'yes' !== get_option( 'woocommerce_coming_soon' )
        && 'KRW' === get_woocommerce_currency() && 0 === wc_get_price_decimals()
        && ! wc_tax_enabled();
}

function record( array $products ): string {
    return wp_json_encode( [
        'key' => wp_generate_uuid4(),
        'end' => $products ? time() + 1800 : 0,
        'products' => $products,
    ] );
}

register_activation_hook( __FILE__, static function () {
    if ( local_store() ) {
        update_option( KEY, record( [] ), false );
    }
} );
register_deactivation_hook( __FILE__, static function () {
    delete_option( KEY );
} );

/** Read through to the database so a concurrent stop is visible within this request. */
function current_record(): ?string {
    global $wpdb;
    return $wpdb->get_var( $wpdb->prepare(
        "SELECT option_value FROM {$wpdb->options} WHERE option_name = %s", KEY
    ) );
}

function replace_record( string $old, array $products ): bool {
    global $wpdb;
    $changed = $wpdb->query( $wpdb->prepare(
        "UPDATE {$wpdb->options} SET option_value = %s WHERE option_name = %s AND BINARY option_value = %s",
        record( $products ), KEY, $old
    ) );
    wp_cache_delete( KEY, 'options' );
    return 1 === $changed;
}

function active( ?array $state, int $now ): bool {
    return is_int( $state['end'] ?? null ) && $now < $state['end'] && $state['end'] <= $now + 1800
        && is_array( $state['products'] ?? null ) && count( $state['products'] ) >= 1
        && count( $state['products'] ) <= 100;
}

function visible( int $id, string $sku ): bool {
    $post = get_post( $id );
    if ( ! $post || 'product' !== $post->post_type || 'publish' !== $post->post_status || '' !== $post->post_password ) {
        return false;
    }
    $p = wc_get_product( $id );
    return $p && $id === $p->get_id() && $p->is_type( 'simple' )
        && preg_match( '/^[1-9][0-9]{0,11}(?:\.0+)?$/D', (string) $p->get_price( 'edit' ) )
        && 'visible' === $p->get_catalog_visibility( 'edit' ) && $sku === $p->get_sku( 'edit' );
}

function selection( string $text ): ?array {
    global $wpdb;
    if ( strlen( $text ) > 8192 ) {
        return null;
    }
    $names = explode( "\n", rtrim( str_replace( "\r\n", "\n", $text ), "\n" ) );
    if ( count( $names ) > 100 || count( $names ) !== count( array_unique( array_map( 'strtolower', $names ) ) ) ) {
        return null;
    }
    foreach ( $names as $sku ) {
        if ( ! preg_match( SKU, $sku ) ) {
            return null;
        }
    }
    $products = [];
    foreach ( $names as $sku ) {
        $ids = $wpdb->get_col( $wpdb->prepare(
            "SELECT product_id FROM {$wpdb->prefix}wc_product_meta_lookup WHERE sku = %s LIMIT 2", $sku
        ) );
        if ( count( $ids ) !== 1 ) {
            return null;
        }
        $id = (int) $ids[0];
        if ( $id < 1 || $id > 1000000000000 || isset( $products[ $id ] ) ||
             ! current_user_can( 'edit_post', $id ) || ! visible( $id, $sku ) ) {
            return null;
        }
        $products[ $id ] = $sku;
    }
    ksort( $products, SORT_NUMERIC );
    return $products;
}

function guest( \WP_REST_Request $request ): bool {
    $query = $request->get_query_params();
    if ( 'GET' !== $request->get_method() || get_current_user_id() || $_COOKIE
        || isset( $_SERVER['PHP_AUTH_USER'] ) || isset( $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] )
        || '' !== (string) $request->get_body() || $request->get_body_params() || $request->get_file_params()
        || ( $query && [ 'rest_route' => $request->get_route() ] !== $query ) ) {
        return false;
    }
    foreach ( [ 'cookie', 'authorization', 'x-wp-nonce', 'cart-token', 'nonce' ] as $header ) {
        if ( null !== $request->get_header( $header ) ) {
            return false;
        }
    }
    return ! WC()->session || ! WC()->session->has_session();
}

/** Read once from the guest Store API. Only the saved selection can supply IDs. */
function rows( array $products ): ?array {
    $batch = new \WP_REST_Request( 'GET', '/wc/store/v1/products' );
    $batch->set_query_params( [
        'include' => implode( ',', array_keys( $products ) ),
        'per_page' => '100',
        '_fields' => 'id,sku,type,prices,is_purchasable,is_in_stock,is_on_backorder',
    ] );
    $response = rest_do_request( $batch );
    $data = $response->get_data();
    if ( 200 !== $response->get_status() || ! is_array( $data ) || count( $products ) !== count( $data ) ) {
        return null;
    }
    $items = [];
    foreach ( $data as $row ) {
        $id = $row['id'] ?? null;
        $sku = $row['sku'] ?? null;
        $prices = (array) ( $row['prices'] ?? [] );
        $price = $prices['price'] ?? null;
        if ( ! is_int( $id ) || ! isset( $products[ $id ] ) || isset( $items[ $id ] )
            || $products[ $id ] !== $sku || ! is_string( $sku ) || ! preg_match( SKU, $sku )
            || 'simple' !== ( $row['type'] ?? null ) || ! visible( $id, $sku )
            || 'KRW' !== ( $prices['currency_code'] ?? null ) || 0 !== ( $prices['currency_minor_unit'] ?? null )
            || isset( $prices['price_range'] ) || ! is_string( $price ) || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $price )
            || ! is_bool( $row['is_in_stock'] ?? null ) || ! is_bool( $row['is_purchasable'] ?? null )
            || ! is_bool( $row['is_on_backorder'] ?? null ) ) {
            return null;
        }
        $ok = $row['is_in_stock'] && $row['is_purchasable'] && ! $row['is_on_backorder'];
        $items[ $id ] = [ $id, $sku, (int) $price, (int) $ok ];
    }
    ksort( $items, SORT_NUMERIC );
    return array_values( $items );
}

function snapshot( \WP_REST_Request $request ): \WP_REST_Response {
    $headers = [ 'Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex' ];
    if ( ROUTE . '.txt' === $request->get_route() ) {
        // WordPress serializes the identical document. Some readers expand JSON by default.
        $headers['Content-Type'] = 'text/plain; charset=utf-8';
        $headers['X-Content-Type-Options'] = 'nosniff';
    }
    $closed = new \WP_REST_Response( [ 'code' => 'unavailable' ], 404, $headers );
    if ( ! supported() || ! guest( $request ) ) {
        return $closed;
    }
    $old = current_record();
    $state = json_decode( $old ?? '', true );
    $observed = time();
    if ( ! active( $state, $observed ) ) {
        return $closed;
    }
    $until = min( $state['end'], $observed + 30 );
    $items = rows( $state['products'] );
    if ( ! $items || current_record() !== $old || time() >= $until ) {
        return $closed;
    }
    return new \WP_REST_Response( [
        'format' => 'ow-lab/1', 'currency' => 'KRW', 'market' => 'lab-kr',
        'observed' => $observed, 'until' => $until, 'items' => $items,
    ], 200, $headers );
}

add_action( 'rest_api_init', static function () {
    if ( local_store() ) {
        register_rest_route( 'offerwatch/v1', '/prices(?:\.txt)?', [
            'methods' => 'GET', 'permission_callback' => '__return_true', 'callback' => __NAMESPACE__ . '\snapshot',
        ] );
    }
} );

function label( string $en, string $ko ): string {
    return str_starts_with( determine_locale(), 'ko' ) ? $ko : $en;
}

add_action( 'admin_menu', static function () {
    if ( local_store() ) {
        add_submenu_page( 'woocommerce', 'OfferWatch Prices', 'OfferWatch Prices', 'manage_woocommerce',
            'offerwatch-prices', __NAMESPACE__ . '\page' );
    }
}, 90 );

function page(): void {
    if ( ! local_store() || ! current_user_can( 'manage_woocommerce' ) ) {
        wp_die( 'Unavailable', '', [ 'response' => 403 ] );
    }
    $old = current_record();
    $state = json_decode( $old ?? '', true );
    if ( empty( $state['key'] ) ) {
        wp_die( 'Reactivate on a local single site.' );
    }
    $live = active( $state, time() );
    $action = $live ? 'stop' : 'publish';
    $nonce = 'ow_prices_' . $action . '_' . $state['key'];
    echo '<div class="wrap"><h1>OfferWatch Prices</h1>';
    if ( 'POST' === $_SERVER['REQUEST_METHOD'] ) {
        $token = $_POST['ow_token'] ?? '';
        if ( ! is_string( $token ) || ! wp_verify_nonce( wp_unslash( $token ), $nonce ) ) {
            wp_die( esc_html( label( 'Refresh the page.', '페이지를 새로 고쳐 주세요.' ) ), '', [ 'response' => 403 ] );
        }
        $text = $_POST['ow_skus'] ?? '';
        $items = $live ? [] : ( supported() && is_string( $text ) ? selection( wp_unslash( $text ) ) : null );
        if ( null === $items ) {
            echo '<p role="alert">' . esc_html( label( 'List rejected. Check the format, exact SKUs, prices, visibility and edit permissions.',
                '게시하지 못했습니다. 형식, 정확한 SKU, 가격, 공개 상태와 편집 권한을 확인하세요.' ) ) . '</p>';
        } elseif ( ! replace_record( $old, $items ) ) {
            wp_die( esc_html( label( 'List changed. Refresh the page.', '목록이 변경됐습니다. 새로 고쳐 주세요.' ) ), '', [ 'response' => 409 ] );
        } else {
            $state = json_decode( current_record() ?? '', true );
            if ( empty( $state['key'] ) ) {
                wp_die( 'Refresh the page.' );
            }
            $live = active( $state, time() );
            $nonce = 'ow_prices_' . ( $live ? 'stop' : 'publish' ) . '_' . $state['key'];
        }
    }
    echo '<p>' . esc_html( label(
        'Private lab only. Anyone who can reach this site can read the selected product IDs, SKUs, prices and availability. Use synthetic data. Stopping does not remove copies.',
        '격리된 시험 매장에서 가상 상품만 사용하세요. 접속 가능한 누구나 선택한 상품 ID, SKU, 가격과 구매 가능 여부를 볼 수 있습니다. 중지해도 이미 전달된 사본은 남습니다.'
    ) ) . '</p>';
    if ( ! supported() ) {
        echo '<p role="alert">' . esc_html( label(
            'List unavailable. Requires a guest catalog, KRW, zero decimal places and no taxes. Keep your real store settings unchanged.',
            '가격표를 제공할 수 없습니다. 비회원 공개, 원화, 소수점 0자리, 세금 계산 끄기가 설정된 시험 매장이 필요합니다. 실제 매장 설정은 그대로 두세요.'
        ) ) . '</p>';
    }
    echo '<form method="post">';
    wp_nonce_field( $nonce, 'ow_token', false );
    if ( $live ) {
        echo '<p>' . esc_html( sprintf( label( '%d selected until %s UTC', '상품 %d개 선택 · %s UTC까지' ),
            count( $state['products'] ), gmdate( 'Y-m-d H:i:s', $state['end'] ) ) ) . '</p>';
        echo '<p>' . esc_html( label( 'Copy into a reader without cookies or login.', '쿠키와 로그인 정보가 없는 도구로 읽으세요.' ) ) . '</p>';
        echo '<p>JSON <code dir="ltr">' . esc_html( rest_url( ROUTE ) ) . '</code></p>';
        echo '<p>' . esc_html( label( 'Compact text', '짧은 텍스트' ) ) . ' <code dir="ltr">'
            . esc_html( rest_url( ROUTE . '.txt' ) ) . '</code></p>';
        submit_button( label( 'Stop sharing', '공개 중지' ) );
    } elseif ( supported() ) {
        echo '<p><label for="ow_skus">' . esc_html( label(
            'Enter 1–100 public simple product SKUs priced in whole won above zero, one per line. Up to 64 letters or digits (ASCII), with dots, underscores and hyphens allowed after the first character.',
            '비밀번호 없이 전체 공개된 단순 상품 중 가격이 1원 이상인 정수인 상품만 사용하세요. SKU 1~100개를 한 줄에 하나씩 입력하세요. 영문·숫자 64자 이내로 첫 글자 뒤에 점, 밑줄, 붙임표를 쓸 수 있습니다.'
        ) ) . '</label></p><textarea name="ow_skus" id="ow_skus" rows="7" cols="40" required></textarea>';
        submit_button( label( 'Share for 30 minutes', '30분 동안 공개' ) );
    }
    echo '</form></div>';
}
