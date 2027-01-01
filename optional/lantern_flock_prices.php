<?php
// Fixed private fixture only. No HTTP route or caller-selected product or amount.
if (PHP_SAPI !== 'cli' || !getenv('OW_LAB') || !defined('ABSPATH')
    || ABSPATH !== getenv('OW_LAB').'/wordpress/' || getcwd() !== getenv('OW_LAB')
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || WP_ENVIRONMENT_TYPE !== 'local'
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null) !== 'versions' || !isset($GLOBALS['input']['flock_prices'])) return;

add_action('wp_loaded', static function() {
    global $wpdb;
    $clock=static fn()=>(int)floor(microtime(true)*1000);
    $start=$clock();
    $r=$GLOBALS['input']['flock_prices'];
    $op=$r['op']??null;
    if (!is_array($r) || !in_array($op,['vary','audit'],true)
        || count($r)!==($op==='vary'?1:2)) throw new RuntimeException('Invalid operation');
    $state=get_option('ow_window');
    $ids=$state['ids']??[];
    if (get_current_user_id()!==0 || !array_is_list($ids) || count($ids)!==442
        || count(array_unique($ids))!==442 || $ids[220]!==$state['pid']
        || wc_get_product($ids[220])?->get_sku()!=='BEAM-17'
        || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0
        || wc_prices_include_tax() || !wc_coupons_enabled()) throw new RuntimeException('Wrong shop');

    $targets=[$ids[0],...array_slice($ids,50,100)];
    $product=static function($id,$sku,$price) {
        $p=wc_get_product($id);
        $post=get_post($id);
        if (!is_int($id) || !$post || $post->post_type!=='product' || $post->post_password!==''
            || !$p || $p->get_id()!==$id || !$p->is_type('simple') || $p->get_sku()!==$sku
            || $p->get_status()!=='publish' || $p->get_catalog_visibility()!=='visible'
            || !$p->is_visible() || !$p->is_purchasable() || !$p->is_in_stock()
            || $p->backorders_allowed() || $p->is_virtual() || $p->get_tax_status()!=='none'
            || $p->is_on_sale() || $p->get_sale_price()!=='' || $p->get_date_on_sale_from()
            || $p->get_date_on_sale_to() || (string)$p->get_regular_price()!==(string)$price
            || (string)$p->get_price()!==(string)$price)
            throw new RuntimeException('Unexpected product or price');
        return $p;
    };
    $items=[];
    foreach ($targets as $i=>$id) {
        $sku='TEA-'.($i===0?1:$i+50);
        $price=104200+max(0,$i-1);
        $items[]=[$id,$sku,$price];
    }
    if ($op==='vary') {
        // Check the entire untouched catalog slice before the first write.
        $before=[];
        foreach ($items as [$id,$sku,$price]) $before[]=$product($id,$sku,104200);
        foreach ($items as $i=>[$id,$sku,$price]) {
            if ($i===0) continue;
            $before[$i]->set_regular_price((string)$price);
            if ($before[$i]->save()!==$id) throw new RuntimeException('Price update failed');
        }
    }
    foreach ($items as $i=>[$id,$sku,$price]) {
        $p=$product($id,$sku,$price);
        $items[$i]=[$p->get_id(),$p->get_sku(),(int)$p->get_price()];
    }
    $out=compact('op','start','items');
    if ($op==='audit') {
        $code=$r['code']??null;
        if (!is_string($code) || !preg_match('/^[A-Z]{4}[0-9]{4}$/D',$code))
            throw new RuntimeException('Wrong public code');
        $cid=(int)wc_get_coupon_id_by_code($code);
        $matches=$wpdb->get_col($wpdb->prepare(
            "SELECT ID FROM $wpdb->posts WHERE post_type='shop_coupon' AND post_status='publish' AND LOWER(post_title)=LOWER(%s) LIMIT 2",
            $code
        ));
        $post=$cid?get_post($cid):null;
        if (!$post || $matches!==[(string)$cid] || $post->post_password!==''
            || $post->post_title!==strtolower($code)) throw new RuntimeException('Ambiguous coupon');
        $c=new WC_Coupon($cid);
        $members=$c->get_product_ids();
        $end=$c->get_date_expires()?->getTimestamp();
        if ($c->get_id()!==$cid || $c->get_code()!==strtolower($code)
            || $c->get_status()!=='publish' || $c->get_discount_type()!=='fixed_cart'
            || (string)$c->get_amount()!=='10000' || !$c->get_individual_use()
            || !$end || $end<=time() || $c->get_free_shipping() || $c->get_virtual()
            || $c->get_minimum_amount() || $c->get_maximum_amount() || $c->get_exclude_sale_items()
            || $c->get_usage_limit() || $c->get_usage_limit_per_user() || $c->get_limit_usage_to_x_items()
            || $c->get_email_restrictions() || $c->get_excluded_product_ids()
            || $c->get_product_categories() || $c->get_excluded_product_categories()
            || get_post_meta($cid,'product_brands',true) || get_post_meta($cid,'exclude_product_brands',true)
            || ($members!==[$ids[0]] && $members!==$targets)
            || get_post_meta($cid,'product_ids',false)!==[implode(',',$members)])
            throw new RuntimeException('Coupon outside fixture');
        $discount=(int)$c->get_amount();
        $out+=compact('code','end','discount','members');
    }
    $out['finish']=$clock();
    if ($out['finish']<$start || ($op==='audit' && $out['finish'] >= $end*1000))
        throw new RuntimeException('Invalid audit time');
    $body=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/flock-prices.json',$body)!==strlen($body))
        throw new RuntimeException('Missing price output');
},35);
