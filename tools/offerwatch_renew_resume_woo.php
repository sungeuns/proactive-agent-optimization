<?php
/**
 * Offline WooCommerce 11.4.1 evaluation. Profile checks from the local OfferWatch batch collector.
 * Arguments: absolute approved-list path, snapshot label r1 through r999999999.
 * No product, customer, cart, order or configuration mutations here.
 */
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) exit(1);

function ow_resume_need($ok): void {
    if (!$ok) throw new RuntimeException('Unsupported local profile');
}

function ow_resume_number($text, int $min): int {
    ow_resume_need(is_string($text) && preg_match('/^(0|[1-9][0-9]{0,8})$/D', $text)
        && (int)$text >= $min);
    return (int)$text;
}

function ow_resume_scope(): void {
    global $wp_filter;
    ow_resume_need(wp_get_environment_type()==='local' && defined('WP_HTTP_BLOCK_EXTERNAL')
        && WP_HTTP_BLOCK_EXTERNAL && defined('DISABLE_WP_CRON') && DISABLE_WP_CRON
        && !wp_using_ext_object_cache() && !is_multisite() && !get_current_user_id() && defined('WC_VERSION') && WC_VERSION==='11.4.1'
        && did_action('woocommerce_init') && !wp_get_mu_plugins()
        && get_option('active_plugins')===['woocommerce/woocommerce.php']
        && get_option('woocommerce_coming_soon')==='no' && get_woocommerce_currency()==='KRW'
        && wc_get_price_decimals()===0 && get_option('woocommerce_manage_stock')==='yes' && !wc_tax_enabled() && wc_shipping_enabled()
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
                ow_resume_need($file && (str_starts_with($file,rtrim(WC_ABSPATH,'/').'/')
                    || str_starts_with($file,ABSPATH.WPINC.'/')));
            }
        }
    }
}

function ow_resume_delivery(string $area): array {
    $zone=WC_Shipping_Zones::get_zone_matching_package([
        'destination'=>['country'=>'KR','state'=>'','city'=>'','postcode'=>$area],
    ]);
    ow_resume_need($zone instanceof WC_Shipping_Zone && $zone->get_id()>0);
    $locations=[];
    foreach ($zone->get_zone_locations() as $item) $locations[]=$item->type.':'.$item->code;
    sort($locations);
    ow_resume_need($locations===['country:KR','postcode:'.$area]);
    $methods=array_values($zone->get_shipping_methods(true));
    ow_resume_need(count($methods)===1 && get_class($methods[0])==='WC_Shipping_Flat_Rate'
        && $methods[0]->id==='flat_rate');
    $config=get_option($methods[0]->get_instance_option_key());
    ow_resume_need(is_array($config) && ($config['tax_status']??null)==='none'
        && ($config['type']??null)==='order');
    foreach ($config as $key=>$value) {
        if (in_array($key,['title','cost','type','tax_status'],true)) continue;
        ow_resume_need(($key==='no_class_cost' || preg_match('/^class_cost_[0-9]+$/D',$key))
            && $value==='');
    }
    return [ow_resume_number($config['cost']??null,0),$methods[0]->get_instance_option_key(),maybe_serialize($config)];
}


function ow_resume_approved(string $file): array {
    ow_resume_need(realpath($file)===$file && is_file($file) && !is_link($file)
        && filesize($file)>0 && filesize($file)<=32768);
    $raw=file_get_contents($file,false,null,0,32769);
    ow_resume_need(is_string($raw) && strlen($raw)<=32768 && str_ends_with($raw,"\n"));
    $lines=explode("\n",substr(str_replace("\r\n","\n",$raw),0,-1));
    ow_resume_need(array_shift($lines)==='shop,sku,zone,id' && count($lines)>0 && count($lines)<=128);
    $items=$ids=[];
    $scope=null;
    foreach ($lines as $line) {
        $fields=explode(',',$line);
        ow_resume_need(count($fields)===4);
        [$shop,$sku,$area,$product]=$fields;
        foreach ([$shop,$sku] as $label)
            ow_resume_need(preg_match('/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/D',$label));
        ow_resume_need(preg_match('/^[0-9]{5}$/D',$area));
        $id=ow_resume_number($product,1);
        $scope??=[$shop,$area];
        $key=strtolower($sku);
        ow_resume_need($scope===[$shop,$area] && !isset($items[$key]) && !isset($ids[$id]));
        $items[$key]=[$sku,$id];
        $ids[$id]=true;
    }
    return [$shop,$area,array_values($items)];
}

function ow_resume_one(string $sku,int $id): array {
    $p=wc_get_product($id);
    ow_resume_need($p && $p->get_id()===$id && get_class($p)==='WC_Product_Simple' && $p->get_sku()===$sku
        && $p->get_status()==='publish' && $p->get_catalog_visibility()==='visible'
        && !post_password_required($p->get_id()) && $p->needs_shipping()
        && !$p->is_virtual() && !$p->is_downloadable() && !$p->get_shipping_class_id()
        && $p->get_tax_status()==='none' && $p->managing_stock() && !$p->backorders_allowed()
        && $p->is_purchasable() && $p->get_min_purchase_quantity()===1);
    $price=ow_resume_number($p->get_price(),1);
    $regular=ow_resume_number($p->get_regular_price(),1);
    // Scheduled sales require independent timing metadata not present in this CSV.
    ow_resume_need(!$p->get_date_on_sale_from() && !$p->get_date_on_sale_to());
    if ($p->get_sale_price()!=='') {
        ow_resume_need($p->is_on_sale() && $price===ow_resume_number($p->get_sale_price(),1)
            && $price<$regular);
    } else ow_resume_need($price===$regular);
    $stock=$p->get_stock_quantity();
    $held=wc_get_held_stock_quantity($p);
    ow_resume_need(is_int($stock) && $stock>=0 && $stock<=999999 && $p->is_in_stock()===($stock>0)
        && is_numeric($held) && (int)$held>=0 && (int)$held<=$stock && (float)$held===(float)(int)$held);
    return [$price,$stock,(int)$held];
}

/**
 * Compare all approved products to one direct read, including reservations.
 * Counting every unexpired reservation is conservative. If the storefront
 * ignores some because of order state, the comparison holds the whole export.
 */
function ow_resume_guard(array $items,string $setting,string $expected): array {
    global $wpdb;
    $ids=implode(',',array_map('intval',array_column($items,1)));
    $sql="SELECT /* resume-board */ p.ID,p.post_status,p.post_type,
        p.post_password='' AS unlocked,
        (SELECT m.meta_value FROM {$wpdb->postmeta} m WHERE m.post_id=p.ID AND m.meta_key='_sku') sku,
        (SELECT m.meta_value FROM {$wpdb->postmeta} m WHERE m.post_id=p.ID AND m.meta_key='_price') price,
        (SELECT m.meta_value FROM {$wpdb->postmeta} m WHERE m.post_id=p.ID AND m.meta_key='_stock') stock,
        (SELECT m.meta_value FROM {$wpdb->postmeta} m WHERE m.post_id=p.ID AND m.meta_key='_stock_status') status,
        (SELECT COALESCE(SUM(r.stock_quantity),0) FROM {$wpdb->wc_reserved_stock} r
          WHERE r.product_id=p.ID AND r.expires>NOW()) held,
        (SELECT o.option_value FROM {$wpdb->options} o WHERE o.option_name=%s) tariff
        FROM {$wpdb->posts} p WHERE p.ID IN ($ids)";
    $rows=$wpdb->get_results($wpdb->prepare($sql,$setting),OBJECT_K);
    ow_resume_need(!$wpdb->last_error && count($rows)===count($items));
    $result=[];
    foreach ($items as [$sku,$id]) {
        $r=$rows[$id]??null;
        ow_resume_need($r && $r->post_status==='publish' && $r->post_type==='product'
            && $r->unlocked==='1' && $r->sku===$sku && $r->tariff===$expected
            && $r->status===((int)$r->stock>0?'instock':'outofstock'));
        $stock=ow_resume_number($r->stock,0);
        $held=ow_resume_number($r->held,0);
        ow_resume_need($held<=$stock && $stock<=999999);
        $result[$id]=[ow_resume_number($r->price,1),$stock,$held];
    }
    return $result;
}

function ow_resume_read(array $params): string {
    ow_resume_need(count($params)===2);
    [$file,$rev]=$params;
    [$shop,$area,$items]=ow_resume_approved($file);
    ow_resume_need(preg_match('/^r[1-9][0-9]{0,8}$/D',$rev));
    ow_resume_scope();
    [$shipping,$setting,$tariff]=ow_resume_delivery($area);
    $first=ow_resume_guard($items,$setting,$tariff);
    $rows=['shop,zone,revision,sku,unit,shipping,fee,stock,held'];
    foreach ($items as [$sku,$id]) {
        $values=ow_resume_one($sku,$id);
        ow_resume_need($values===$first[$id]);
        [$price,$stock,$held]=$values;
        ow_resume_need($price+$shipping<=999999999);
        $rows[]=implode(',',[$shop,$area,$rev,$sku,$price,$shipping,0,$stock,$held]);
    }
    ow_resume_need(ow_resume_guard($items,$setting,$tariff)===$first);
    return implode("\n",$rows)."\n";
}

try {
    $readsOnly=static function($sql) {
        ow_resume_need(preg_match('/^\s*SELECT\b/i',$sql));
        return $sql;
    };
    add_filter('query',$readsOnly,PHP_INT_MAX);
    try {
        $packet=ow_resume_read($args??[]);
    } finally {
        remove_filter('query',$readsOnly,PHP_INT_MAX);
    }
    echo $packet;
} catch (Throwable $error) {
    WP_CLI::error('OfferWatch export held');
}
