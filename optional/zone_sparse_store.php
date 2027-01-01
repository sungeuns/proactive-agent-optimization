<?php
// CLI-only lab. The surrounding bootstrap supplies zone_methods and zone_cart.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)
    || !function_exists('zone_cart') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON) exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();

function sparse_seed(): void {
    offerwatch_meter_check(!get_option('ow_sparse_ids') && !term_exists('ow-exempt', 'product_shipping_class'));
    $term = wp_insert_term('Synthetic exception', 'product_shipping_class', ['slug'=>'ow-exempt']);
    offerwatch_meter_check(!is_wp_error($term));
    $class = (int)$term['term_id'];
    zone_set(['default'=>['fee'=>301, 'threshold'=>20000], '63122'=>['fee'=>0, 'threshold'=>20000]]);
    $key = zone_methods('63122')['flat_rate']->get_instance_option_key();
    update_option($key, get_option($key) + ['no_class_cost'=>'301', 'class_cost_'.$class=>'0']);
    $ids = [];
    for ($i=0; $i<100; ++$i) {
        $sku = sprintf('X%02d', $i);
        offerwatch_meter_check(!wc_get_product_id_by_sku($sku));
        $product = new WC_Product_Simple();
        $product->set_name('Synthetic '.$sku);
        $product->set_sku($sku);
        $product->set_status('publish');
        $product->set_tax_status('none');
        $product->set_regular_price('11000');
        $product->set_sale_price((string)(9700+$i));
        $product->set_price((string)(9700+$i));
        if ($i === 37) $product->set_shipping_class_id($class);
        $ids[$sku] = $product->save();
    }
    offerwatch_meter_check(add_option('ow_sparse_ids', $ids));
    WC_Cache_Helper::get_transient_version('shipping', true);
}

function sparse_policy(): array {
    $classes = get_terms(['taxonomy'=>'product_shipping_class','hide_empty'=>false]);
    offerwatch_meter_check(is_array($classes) && count($classes) === 1 && $classes[0]->slug === 'ow-exempt');
    $class = $classes[0]->term_id;
    $extra = 'class_cost_'.$class;
    offerwatch_meter_check(!(new WC_Shipping_Zone(0))->get_shipping_methods(false)
        && !has_action('woocommerce_flat_rate_shipping_add_rate'));
    foreach (WC_Shipping_Zones::get_zones() as $zone) {
        offerwatch_meter_check(count((new WC_Shipping_Zone($zone['zone_id']))->get_shipping_methods(false)) === 2);
    }
    $fees = [];
    foreach (['04524','63122'] as $postcode) {
        $methods = zone_methods($postcode);
        $minimum = get_option($methods['free_shipping']->get_instance_option_key());
        $flat = get_option($methods['flat_rate']->get_instance_option_key());
        offerwatch_meter_check($minimum === [
            'title'=>'Minimum','requires'=>'min_amount','min_amount'=>'20000','ignore_discounts'=>'no',
        ]);
        $base = ['title'=>'Fixed','cost'=>'301','tax_status'=>'none','type'=>'order'];
        if ($postcode === '04524') {
            offerwatch_meter_check($flat === $base);
            $fees['default'] = offerwatch_meter_won($flat['cost']);
        } else {
            $base['cost'] = '0';
            offerwatch_meter_check($flat === $base + ['no_class_cost'=>'301', $extra=>'0']);
            $fees['normal'] = offerwatch_meter_won($flat['no_class_cost']);
            $fees['special'] = offerwatch_meter_won($flat[$extra]);
        }
    }
    return [$fees, $class];
}

function sparse_ids(): array {
    $ids = get_option('ow_sparse_ids');
    offerwatch_meter_check(is_array($ids) && count($ids) === 100);
    offerwatch_meter_ids(array_values($ids));
    foreach (array_keys($ids) as $i=>$sku) offerwatch_meter_check($sku === sprintf('X%02d', $i));
    return $ids;
}

function sparse_set(array $ids, int $class, array $indices): void {
    offerwatch_meter_check(array_is_list($indices) && count($indices) <= 100);
    $selected = [];
    foreach ($indices as $i) {
        offerwatch_meter_check(is_int($i) && $i >= 0 && $i < 100 && !isset($selected[$i]));
        $selected[$i] = true;
    }
    foreach (array_values($ids) as $i=>$id) {
        $p = wc_get_product($id);
        offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple'
            && $p->get_sku() === sprintf('X%02d', $i));
        $target = isset($selected[$i]) ? $class : 0;
        if ((int)$p->get_shipping_class_id() !== $target) {
            $p->set_shipping_class_id($target);
            $p->save();
        }
    }
    WC_Cache_Helper::get_transient_version('shipping', true);
}

// Always get public prices from WooCommerce's Store API. A private read adds
// only the actual class assignment after cross-checking the product object.
function sparse_items(array $ids, int $class, bool $public): array {
    $req = new WP_REST_Request('GET', '/wc/store/v1/products');
    $req->set_query_params(['per_page'=>100, 'include'=>array_values($ids), 'orderby'=>'include',
        '_fields'=>'id,sku,type,prices,on_sale,is_purchasable,is_in_stock,is_on_backorder,has_options']);
    $reply = rest_do_request($req);
    offerwatch_meter_check($reply->get_status() === 200);
    $rows = json_decode(wp_json_encode($reply->get_data()), true, 64, JSON_THROW_ON_ERROR);
    offerwatch_meter_check(count($rows) === count($ids));
    $items = [];
    foreach ($ids as $sku=>$id) {
        $row = $rows[count($items)];
        $price = $row['prices']['price'];
        offerwatch_meter_check($row['sku'] === $sku && $row['id'] === $id && $row['type'] === 'simple'
            && $row['on_sale'] && !$row['has_options'] && $row['is_purchasable'] && $row['is_in_stock']
            && !$row['is_on_backorder'] && $row['prices']['regular_price'] === '11000'
            && $row['prices']['sale_price'] === $price && $price === (string)(9700+(int)substr($sku, 1))
            && $row['prices']['currency_code'] === 'KRW' && $row['prices']['currency_minor_unit'] === 0);
        if ($public) {
            $items[] = [$row['sku'], $price];
            continue;
        }
        $p = wc_get_product($id);
        offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === $sku
            && $p->get_status() === 'publish' && $p->get_catalog_visibility() === 'visible'
            && get_post_field('post_password', $id, 'raw') === '' && $p->get_price() === $price
            && $p->get_regular_price() === '11000' && $p->get_sale_price() === $price
            && $p->get_tax_status() === 'none' && $p->get_backorders() === 'no'
            && !$p->is_downloadable() && $p->needs_shipping() && !$p->is_virtual());
        $free = (int)$p->get_shipping_class_id() === $class;
        $terms = wp_get_object_terms($id, 'product_shipping_class', ['fields'=>'ids']);
        offerwatch_meter_check($terms === ($free ? [$class] : []));
        $items[] = [$sku, $price, $free];
    }
    return $items;
}

function sparse_quote(array $ids, int $class, array $skus, string $postcode): array {
    offerwatch_meter_check(in_array($postcode, ['04524','63122'], true)
        && array_is_list($skus) && count($skus) >= 1 && count($skus) <= 100);
    $selected = [];
    foreach ($skus as $sku) {
        offerwatch_meter_check(is_string($sku) && isset($ids[$sku]) && !isset($selected[$sku]));
        $selected[$sku] = $ids[$sku];
    }
    $items = sparse_items(array_intersect_key($ids, $selected), $class, false);
    $prices = array_column($items, 1, 0);
    wc_load_cart();
    $wc = WC();
    remove_action('shutdown', [$wc->customer, 'save'], 10);
    $seen = $rows = [];
    try {
        foreach ($selected as $sku=>$id) {
            $wc->session->destroy_session();
            $wc->customer = new WC_Customer(0, true);
            $guest = $wc->session->get_customer_id();
            offerwatch_meter_check(is_string($guest) && $guest !== '' && !isset($seen[$guest])
                && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
                && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
                && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->cart->get_applied_coupons()
                && !$wc->shipping()->get_packages());
            $seen[$guest] = true;
            $rows[] = zone_cart($postcode, $id, $sku, $prices[$sku]);
            offerwatch_meter_check($wc->session->get_customer_id() === $guest
                && !get_current_user_id() && !$wc->customer->get_id());
        }
    } finally {
        $wc->session->destroy_session();
    }
    offerwatch_meter_check(!$wc->cart->get_cart());
    return $rows;
}

if ($role === 'sparse_seed' && !$input) {
    sparse_seed();
    ow_reply(['created'=>100]);
}
$ids = sparse_ids();
if ($role === 'sparse_public' && !$input) ow_reply(sparse_items($ids, 0, true));
[$fees, $class] = sparse_policy();
if ($role === 'sparse_set' && array_keys($input) === ['indices']) {
    sparse_set($ids, $class, $input['indices']);
    ow_reply(['saved'=>count($input['indices'])]);
}
if ($role === 'sparse_view' && !$input) ow_reply(['items'=>sparse_items($ids, $class, false)] + $fees);
if ($role === 'sparse_quote' && count($input) === 2 && isset($input['skus'], $input['postcode'])
    && is_string($input['postcode'])) ow_reply(sparse_quote($ids, $class, $input['skus'], $input['postcode']));
exit(1);
