<?php
/**
 * WP-CLI eval-file observer for a local, offline, Woo-only test shop.
 * Arguments: public shop alias, public SKU, five-digit KR tariff area.
 * No product, customer, cart, order or configuration mutations here.
 */
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) exit(1);

function ow_clerk_need($ok): void {
    if (!$ok) throw new RuntimeException('Unsupported local profile');
}

function ow_clerk_number($text, int $min): int {
    ow_clerk_need(is_string($text) && preg_match('/^(0|[1-9][0-9]{0,9})$/D', $text)
        && (int)$text >= $min);
    return (int)$text;
}

function ow_clerk_scope(): void {
    global $wp_filter;
    ow_clerk_need(wp_get_environment_type()==='local' && defined('WP_HTTP_BLOCK_EXTERNAL')
        && WP_HTTP_BLOCK_EXTERNAL && defined('DISABLE_WP_CRON') && DISABLE_WP_CRON
        && !is_multisite() && !get_current_user_id() && defined('WC_VERSION') && WC_VERSION==='11.4.1'
        && did_action('woocommerce_init') && !wp_get_mu_plugins()
        && get_option('active_plugins')===['woocommerce/woocommerce.php']
        && get_option('woocommerce_coming_soon')==='no' && get_woocommerce_currency()==='KRW'
        && wc_get_price_decimals()===0 && !wc_tax_enabled() && wc_shipping_enabled()
        && isset(WC()->countries->get_shipping_countries()['KR'])
        && isset(WC()->countries->get_allowed_countries()['KR']));
    // Reject custom callbacks at the supported pricing and availability boundaries.
    foreach (['woocommerce_before_calculate_totals','woocommerce_cart_calculate_fees',
        'woocommerce_package_rates','woocommerce_shipping_flat_rate_is_available',
        'woocommerce_product_get_price','woocommerce_product_get_stock_quantity',
        'woocommerce_is_purchasable','woocommerce_product_is_in_stock',
        'woocommerce_quantity_input_min','woocommerce_quantity_input_max',
        'woocommerce_evaluate_shipping_cost_args','woocommerce_cart_shipping_packages'] as $tag) {
        foreach (($wp_filter[$tag]->callbacks ?? []) as $entries) {
            foreach ($entries as $entry) {
                $fn=new ReflectionFunction(Closure::fromCallable($entry['function']));
                $file=$fn->getFileName();
                ow_clerk_need($file && (str_starts_with($file,rtrim(WC_ABSPATH,'/').'/')
                    || str_starts_with($file,ABSPATH.WPINC.'/')));
            }
        }
    }
}

function ow_clerk_delivery(string $area): int {
    $zone=WC_Shipping_Zones::get_zone_matching_package([
        'destination'=>['country'=>'KR','state'=>'','city'=>'','postcode'=>$area],
    ]);
    ow_clerk_need($zone instanceof WC_Shipping_Zone && $zone->get_id()>0);
    $locations=[];
    foreach ($zone->get_zone_locations() as $item) $locations[]=$item->type.':'.$item->code;
    sort($locations);
    ow_clerk_need($locations===['country:KR','postcode:'.$area]);
    $methods=array_values($zone->get_shipping_methods(true));
    ow_clerk_need(count($methods)===1 && get_class($methods[0])==='WC_Shipping_Flat_Rate'
        && $methods[0]->id==='flat_rate');
    $config=get_option($methods[0]->get_instance_option_key());
    ow_clerk_need(is_array($config) && ($config['tax_status']??null)==='none'
        && ($config['type']??null)==='order');
    foreach ($config as $key=>$value) {
        if (in_array($key,['title','cost','type','tax_status'],true)) continue;
        ow_clerk_need(($key==='no_class_cost' || preg_match('/^class_cost_[0-9]+$/D',$key))
            && $value==='');
    }
    return ow_clerk_number($config['cost']??null,0);
}

function ow_clerk_read(array $args): array {
    ow_clerk_need(count($args)===3);
    [$shop,$sku,$area]=$args;
    foreach ([$shop,$sku] as $label) ow_clerk_need(is_string($label)
        && preg_match('/^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/D',$label));
    ow_clerk_need(is_string($area) && preg_match('/^[0-9]{5}$/D',$area));
    ow_clerk_scope();
    $start=(int)floor(microtime(true)*1000);
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    ow_clerk_need($p && get_class($p)==='WC_Product_Simple' && $p->get_sku()===$sku
        && $p->get_status()==='publish' && $p->get_catalog_visibility()==='visible'
        && !post_password_required($p->get_id()) && $p->needs_shipping()
        && !$p->is_virtual() && !$p->is_downloadable() && !$p->get_shipping_class_id()
        && $p->get_tax_status()==='none' && $p->managing_stock() && !$p->backorders_allowed()
        && $p->is_purchasable() && $p->get_min_purchase_quantity()===1);
    $price=ow_clerk_number($p->get_price(),1);
    $regular=ow_clerk_number($p->get_regular_price(),1);
    $until=$start+30000;
    if ($p->get_sale_price()!=='') {
        ow_clerk_need($p->is_on_sale() && $price===ow_clerk_number($p->get_sale_price(),1)
            && $price<$regular);
        if ($p->get_date_on_sale_to()) $until=min($until,$p->get_date_on_sale_to()->getTimestamp()*1000);
    } else ow_clerk_need($price===$regular);
    $fee=ow_clerk_delivery($area);
    $stock=$p->get_stock_quantity();
    $held=wc_get_held_stock_quantity($p);
    ow_clerk_need(is_int($stock) && $stock>=0 && is_numeric($held)
        && (int)$held>=0 && (float)$held===(float)(int)$held);
    $ok=$p->is_in_stock() && $stock>$held;
    $end=(int)floor(microtime(true)*1000);
    ow_clerk_need($end>=$start && $end-$start<=1000 && $end+1000<$until);
    return [$shop,$sku,$area,$start,$price,$fee,(int)$ok,$until];
}

try {
    $sample=ow_clerk_read($args??[]);
    echo json_encode($sample,JSON_THROW_ON_ERROR|JSON_UNESCAPED_SLASHES),"\n";
} catch (Throwable $error) {
    WP_CLI::error('Clerk: hold');
}
