<?php
// Standalone CLI fixture for a disposable, local WooCommerce store only.
namespace OfferWatch\SaveTrial;

if ( PHP_SAPI !== 'cli' || ! defined( 'ABSPATH' ) || ABSPATH !== getenv( 'OW_LAB' ) . '/wordpress/'
    || 'local' !== wp_get_environment_type() || ! defined('WC_VERSION') || WC_VERSION !== '11.4.1' ) {
    exit(1);
}

const META = '_ow_test_last_regular';

function handle( $product ): void {
    if ( ! $product instanceof \WC_Product || ! $product->is_type('simple') ) return;
    $id = $product->get_id();
    $p = wc_get_product( $id );
    $post = get_post( $id );
    if ( ! $p || ! $post || $post->post_status !== 'publish' || $post->post_password !== ''
        || ! $p->is_type('simple') || ! $p->is_in_stock() || ! $p->is_visible()
        || $p->get_catalog_visibility() !== 'visible' || $p->get_sku() !== $product->get_sku()
        || ! preg_match('/^WX-10[1-8]$/D', $p->get_sku())
        || $p->get_sale_price('edit') !== '' || $p->get_date_on_sale_from('edit') || $p->get_date_on_sale_to('edit')
        || $p->is_on_sale() || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0 ) return;
    $price = $p->get_regular_price('edit');
    if ( ! preg_match('/^[1-9][0-9]{0,9}$/D', $price) || $price !== $p->get_price()
        || $price !== $p->get_price('edit') || $price !== get_post_meta($id, '_price', true) ) return;
    $now = (int) floor(microtime(true) * 1000);
    $old = proof($p);
    if ( $old[0] >= $now ) return;
    update_post_meta($id, META, [$p->get_sku(), $now, (int) $price]);
}

function proof( $p ): array {
    $records = get_post_meta($p->get_id(), META, false);
    if ( ! $records ) return [0, 0];
    $row = $records[0];
    if ( count($records) !== 1 || ! is_array($row) || array_keys($row) !== [0,1,2]
        || $row[0] !== $p->get_sku() || ! is_int($row[1]) || $row[1] < 1
        || ! is_int($row[2]) || $row[2] < 1 ) throw new \RuntimeException('Bad trial proof');
    return [$row[1], $row[2]];
}

add_action('woocommerce_after_product_object_save', __NAMESPACE__ . '\\handle', 20, 1);

if ( $role === 'proof' ) {
    $result=[];
    for ( $i = 101; $i <= 108; $i++ ) {
        $sku = 'WX-' . $i;
        $p = wc_get_product(wc_get_product_id_by_sku($sku));
        if ( ! $p || $p->get_sku() !== $sku ) exit(1);
        $result[] = [$sku, ...proof($p)];
    }
    ow_reply($result);
}
