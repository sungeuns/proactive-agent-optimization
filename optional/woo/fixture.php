<?php
// Synthetic items only. Loaded from bootstrap.php after a private installation.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/') exit(1);

function ow_terms(array $input): array {
    $ids=get_option('ow_methods');
    $cost=(int)($input['cost']??15000);
    $minimum=(int)($input['threshold']??100000);
    $ignore=($input['before_coupon']??false) ? 'yes' : 'no';
    update_option('woocommerce_free_shipping_'.$ids['free_shipping'].'_settings',[
        'title'=>'Minimum order','requires'=>'min_amount','min_amount'=>(string)$minimum,
        'ignore_discounts'=>$ignore,
    ]);
    update_option('woocommerce_flat_rate_'.$ids['flat_rate'].'_settings',[
        'title'=>'Standard','cost'=>(string)$cost,'tax_status'=>'none','type'=>'order',
    ]);
    WC_Cache_Helper::get_transient_version('shipping',true);
    return ['fee'=>$cost,'minimum'=>$minimum,'before_coupon'=>$ignore==='yes'];
}

function ow_item(WC_Product $p, array $f): int {
    $p->set_name('Example '.$f['sku']);
    $p->set_sku($f['sku']);
    $p->set_status('publish');
    $p->set_virtual($f['virtual']??false);
    $p->set_tax_status(($f['taxable']??false)?'taxable':'none');
    $p->set_regular_price((string)($f['regular']??$f['price']));
    if (isset($f['regular'])) {
        $p->set_sale_price((string)$f['price']);
        $p->set_date_on_sale_from(strtotime(!empty($f['future'])?'2030-01-31 07:00:00 UTC':'2026-01-01 00:00:00 UTC'));
        $p->set_date_on_sale_to(strtotime('2030-01-31 09:00:00 UTC'));
    }
    $p->set_price((string)(!empty($f['future']) ? $f['regular'] : $f['price']));
    $p->set_stock_status(($f['stock']??true)?'instock':'outofstock');
    return $p->save();
}

function ow_seed(array $input): array {
    if (get_option('ow_methods')) throw new RuntimeException('Use a new private store');
    foreach ([
        'currency'=>'KRW','price_num_decimals'=>'0','price_decimal_sep'=>'.',
        'price_thousand_sep'=>',','currency_pos'=>'right','default_country'=>'KR',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'shipping_hide_rates_when_free'=>'yes','enable_coupons'=>'yes',
        'calc_taxes'=>'yes','tax_based_on'=>'shipping','prices_include_tax'=>'no',
        'tax_display_shop'=>'excl','tax_display_cart'=>'excl','manage_stock'=>'yes',
        'hide_out_of_stock_items'=>'no','default_customer_address'=>'base'
    ] as $key=>$val) update_option("woocommerce_$key",$val);
    $zone=new WC_Shipping_Zone();
    $zone->set_zone_name('Synthetic Korea');
    $zone->add_location('KR','country');
    $zone->save();
    $ids=[];
    foreach (['free_shipping','flat_rate'] as $type) {
        $ids[$type]=$zone->add_shipping_method($type);
        if (!$ids[$type]) throw new RuntimeException('No delivery method');
    }
    update_option('ow_methods',$ids);
    $terms=ow_terms($input);
    WC_Tax::_insert_tax_rate([
        'tax_rate_country'=>'KR','tax_rate_state'=>'','tax_rate'=>'10.0000',
        'tax_rate_name'=>'Lab tax','tax_rate_priority'=>1,'tax_rate_compound'=>0,
        'tax_rate_shipping'=>0,'tax_rate_order'=>1,'tax_rate_class'=>'',
    ]);
    $products=[];
    foreach ($input['items'] as $item) {
        $products[$item['sku']]=ow_item(new WC_Product_Simple(),$item);
    }
    $parent=new WC_Product_Variable();
    $parent->set_name('Example options');
    $parent->set_sku('BED');
    $parent->set_status('publish');
    $parent->set_tax_status('none');
    $attr=new WC_Product_Attribute();
    $attr->set_name('size');
    $attr->set_variation(true);
    $attr->set_visible(true);
    $attr->set_options(['single','queen','king']);
    $parent->set_attributes([$attr]);
    $products['BED']=$parent->save();
    foreach (['single'=>80000,'queen'=>120000,'king'=>130000] as $label=>$amount) {
        $child=new WC_Product_Variation();
        $child->set_parent_id($products['BED']);
        $child->set_attributes(['size'=>$label]);
        $sku='BED-'.strtoupper($label);
        $products[$sku]=ow_item($child,['sku'=>$sku,'price'=>$amount,'stock'=>$label!=='king']);
    }
    WC_Product_Variable::sync($parent);
    foreach (['save10'=>10000,'one'=>1,'private'=>10000,'ended'=>10000] as $name=>$amount) {
        $coupon=new WC_Coupon();
        $coupon->set_code($name);
        $coupon->set_discount_type('fixed_cart');
        $coupon->set_amount($amount);
        if ($name==='private') $coupon->set_email_restrictions(['guest@example.invalid']);
        if ($name==='ended') $coupon->set_date_expires('2021-01-01');
        $coupon->save();
    }
    return ['ids'=>$products,'methods'=>$ids,'terms'=>$terms];
}

function ow_page(int $id): array {
    global $product;
    $product=wc_get_product($id);
    if (!$product) throw new RuntimeException('Missing product');
    $schema=new WC_Structured_Data();
    $schema->generate_product_data($product);
    $markup=$schema->get_structured_data(['product']);
    ob_start();
    woocommerce_template_single_price();
    $html=ob_get_clean();
    return ['sku'=>$product->get_sku(),'schema'=>$markup,'html'=>$html,
       'stock'=>$product->is_in_stock(),'type'=>$product->get_type()];
}

function ow_fixture(string $role, array $input): array {
    switch ($role) {
        case 'seed': return ow_seed($input);
        case 'terms': return ow_terms($input);
        case 'pages': return array_map('ow_page',$input['ids']);
        case 'map':
            global $wpdb;
            $before = $wpdb->num_queries;
            $rows = (new WP_Sitemaps_Posts())->get_url_list(1, 'product');
            $xml = (new WP_Sitemaps_Renderer())->get_sitemap_xml($rows);
            $queries = $wpdb->num_queries - $before;
            $links = [];
            foreach ($input['ids'] as $id) {
                $links[] = get_permalink($id);
            }
            return ['xml'=>$xml, 'queries'=>$queries, 'links'=>$links];
        case 'orders': return ['count'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids']))];
        case 'update':
            $p=wc_get_product((int)$input['id']);
            if (isset($input['stock'])) $p->set_stock_status($input['stock']?'instock':'outofstock');
            if (isset($input['price'])) {
                $p->set_regular_price((string)$input['price']);
                $p->set_price((string)$input['price']);
            }
            return ['id'=>$p->save()];
        default: throw new RuntimeException('Unknown laboratory operation');
    }
}
