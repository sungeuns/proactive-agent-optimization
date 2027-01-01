<?php
// Disposable lab only, stdin via the existing private WordPress CLI bootstrap.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || wp_get_environment_type() !== 'local'
    || get_current_user_id() !== 0 || !get_option('ow_methods') || $_COOKIE) exit(1);
require_once __DIR__.'/woo/rest.php';
require_once dirname(__DIR__).'/tools/meter.php';

function tray_check($ok): void {
    if (!$ok) throw new RuntimeException('Unexpected isolated cart state.');
}

function tray_catalog(): array {
    $skus = [];
    foreach (['A'=>5, 'B'=>5, 'C'=>15] as $prefix=>$n) {
        for ($i=0; $i<$n; ++$i) $skus[] = $prefix.$i;
    }
    return $skus;
}

function tray_ids($skus): array {
    tray_check(is_array($skus) && array_is_list($skus) && count($skus) > 0 && count($skus) <= 25);
    $ids = [];
    foreach ($skus as $sku) {
        tray_check(is_string($sku) && in_array($sku, tray_catalog(), true) && !isset($ids[$sku]));
        $id = wc_get_product_id_by_sku($sku);
        tray_check(is_int($id) && $id > 0);
        $ids[$sku] = $id;
    }
    return $ids;
}

// Separate fixture writers, never reachable via the quote operation.
if ($role === 'tray_seed' && !$input) {
    require_once __DIR__.'/woo/fixture.php';
    $ids = [];
    foreach (array_slice(tray_catalog(),10) as $sku) {
        tray_check(!wc_get_product_id_by_sku($sku));
        $ids[$sku] = ow_item(new WC_Product_Simple(), ['sku'=>$sku, 'price'=>110000]);
    }
    ow_reply($ids);
}
if ($role === 'tray_sale' && array_keys($input) === ['unavailable']) {
    $missing = $input['unavailable'];
    if ($missing !== []) tray_ids($missing);
    foreach (tray_catalog() as $i=>$sku) {
        $p = wc_get_product(wc_get_product_id_by_sku($sku));
        tray_check($p && $p->get_sku() === $sku && $p->get_regular_price() === '110000');
        $price = (string)[97000,96000,95000,97000,98000][$i%5];
        $p->set_sale_price($price);
        $p->set_price($price);
        $p->set_stock_status(in_array($sku, $missing, true) ? 'outofstock' : 'instock');
        $p->save();
    }
    ow_reply(['saved'=>25]);
}

function tray_read(array $skus): array {
    global $wpdb;
    $queries = $wpdb->num_queries;
    $ids = tray_ids($skus);
    $sorted = array_values($ids);
    sort($sorted, SORT_NUMERIC);
    $meter = offerwatch_meter_read($sorted);
    $approved = array_column($meter['products'], null, 'sku');
    $seen = [];
    $rows = [];
    wc_load_cart();
    $wc = WC();
    // destroy_session() also empties the Woo cart, resets fee and shipping
    // state and rotates the guest ID. Replace the customer object as well.
    remove_action('shutdown', [$wc->customer, 'save'], 10);
    foreach ($ids as $sku=>$id) {
        $product = $approved[$sku] ?? null;
        tray_check($product && $product['id'] === $id);
        $wc->session->destroy_session();
        $wc->customer = new WC_Customer(0, true);
        $guest = $wc->session->get_customer_id();
        tray_check(is_string($guest) && $guest !== '' && !isset($seen[$guest])
            && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
            && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
            && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->cart->get_applied_coupons()
            && !$wc->shipping()->get_packages());
        $seen[$guest] = true;
        $receipt = offerwatch_rest($id, []);
        tray_check($wc->session->get_customer_id() === $guest && !get_current_user_id());
        if (!$product['is_in_stock']) {
            tray_check($receipt['status'] === 'unavailable' && !$wc->cart->get_cart());
            $rows[] = [$sku,null,null];
            continue;
        }
        tray_check($receipt['status'] === 'ready' && $receipt['sku'] === $sku
            && $receipt['currency'] === 'KRW' && $receipt['decimals'] === 0
            && $receipt['count'] === 1 && $receipt['discount'] === 0 && $receipt['tax'] === 0
            && !$receipt['coupon_applied'] && !$wc->cart->get_applied_coupons() && !$wc->cart->get_fees());
        $cart = array_values($wc->cart->get_cart());
        tray_check(count($cart) === 1 && $cart[0]['product_id'] === $id && $cart[0]['quantity'] === 1);
        $amount = $receipt['total'] - $receipt['shipping'];
        tray_check((string)$amount === $product['prices']['price']
            && (float)$cart[0]['line_total'] === (float)$amount);
        $rows[] = [$sku,(string)$amount,(string)$receipt['total']];
    }
    $wc->session->destroy_session();
    tray_check(!$wc->cart->get_cart());
    return ['rows'=>$rows, 'guests'=>count($seen), 'queries'=>$wpdb->num_queries-$queries];
}

try {
    tray_check(in_array($role, ['tray', 'tray_stats'], true) && array_keys($input) === ['skus']);
    $result = tray_read($input['skus']);
    ow_reply($role === 'tray' ? $result['rows'] : $result);
} catch (Throwable $error) {
    ow_reply(['rejected'=>true]);
}
