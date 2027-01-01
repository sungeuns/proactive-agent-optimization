<?php
// Fixed private fixture only. No HTTP route or caller-selected product or amount.
if (PHP_SAPI !== 'cli' || !getenv('OW_LAB') || !defined('ABSPATH')
    || ABSPATH !== getenv('OW_LAB').'/wordpress/' || getcwd() !== getenv('OW_LAB')
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || WP_ENVIRONMENT_TYPE !== 'local'
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null) !== 'versions' || !isset($GLOBALS['input']['tide'])) return;

add_action('wp_loaded', static function() {
    global $wpdb;
    $clock=static fn()=>(int)floor(microtime(true)*1000);
    $start=$clock();
    $r=$GLOBALS['input']['tide'];
    $op=$r['op']??null;
    if (!is_array($r) || !in_array($op,['base','rise','reset','audit'],true)
        || count($r)!==($op==='audit'?2:1)) throw new RuntimeException('Invalid operation');
    $state=get_option('ow_window');
    $ids=$state['ids']??[];
    if (get_current_user_id()!==0 || !is_array($ids) || !array_is_list($ids) || count($ids)!==442
        || count(array_unique($ids))!==442 || $ids[220]!==$state['pid']
        || wc_get_product($ids[220])?->get_sku()!=='BEAM-17'
        || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0
        || wc_prices_include_tax() || !wc_coupons_enabled()) throw new RuntimeException('Wrong shop');

    $targets=[$ids[0],...array_slice($ids,50,4)];
    $skus=['TEA-1','TEA-51','TEA-52','TEA-53','TEA-54'];
    $base=[104200,104200,110000,109999,99999];
    $rise=$base;
    $rise[1]=110001;
    $product=static function($id,$sku) {
        $p=wc_get_product($id);
        $post=get_post($id);
        if (!is_int($id) || !$post || $post->post_type!=='product' || $post->post_password!==''
            || !$p || $p->get_id()!==$id || !$p->is_type('simple') || $p->get_sku()!==$sku
            || $p->get_status()!=='publish' || $p->get_catalog_visibility()!=='visible'
            || !$p->is_visible() || !$p->is_purchasable() || !$p->is_in_stock()
            || $p->backorders_allowed() || $p->is_virtual() || $p->get_tax_status()!=='none'
            || $p->is_on_sale() || $p->get_sale_price()!=='' || $p->get_date_on_sale_from()
            || $p->get_date_on_sale_to() || !$p->needs_shipping() || $p->get_shipping_class_id()
            || !preg_match('/^[1-9][0-9]{0,7}$/D',(string)$p->get_regular_price())
            || (string)$p->get_price()!==(string)$p->get_regular_price())
            throw new RuntimeException('Unexpected product or price');
        return $p;
    };

    // Validate the complete starting state before any writes, even for one SKU.
    $products=$prices=[];
    foreach ($targets as $i=>$id) {
        $products[$i]=$product($id,$skus[$i]);
        $prices[]=(int)$products[$i]->get_price();
    }
    if ($op==='base') {
        if ($prices!==array_fill(0,5,104200)) throw new RuntimeException('Expected fresh seed');
        $next=$base;
    } else {
        if ($prices!==$base && $prices!==$rise) throw new RuntimeException('Unexpected price state');
        $next=match ($op) {
            'rise'=>$rise,
            'reset'=>$base,
            'audit'=>$prices,
        };
    }
    foreach ($targets as $i=>$id) {
        if ($prices[$i]===$next[$i]) continue;
        $products[$i]->set_regular_price((string)$next[$i]);
        if ($products[$i]->save()!==$id) throw new RuntimeException('Price update failed');
    }
    $items=[];
    foreach ($targets as $i=>$id) {
        $p=$product($id,$skus[$i]);
        if ((int)$p->get_price()!==$next[$i]) throw new RuntimeException('Price readback failed');
        $items[]=[$p->get_id(),$p->get_sku(),(int)$p->get_price()];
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
            || ($members[0]??null)!==$targets[0]
            || $members!==array_values(array_intersect($targets,$members))
            || get_post_meta($cid,'product_ids',false)!==[implode(',',$members)])
            throw new RuntimeException('Coupon outside fixture');
        $discount=(int)$c->get_amount();

        // Both countries use exactly one whole-country zone and two seeded methods.
        if (!get_option('ow_methods') || get_option('woocommerce_shipping_hide_rates_when_free')!=='yes'
            || get_option('woocommerce_ship_to_countries')!=='all'
            || count(WC_Shipping_Zones::get_zones())!==2)
            throw new RuntimeException('Unexpected shipping setup');
        $zones=[];
        foreach (['KR','JP'] as $country) {
            $zone=WC_Shipping_Zones::get_zone_matching_package([
                'destination'=>['country'=>$country,'state'=>'','postcode'=>''],
            ]);
            $locations=array_values($zone->get_zone_locations());
            if (!$zone->get_id() || count($locations)!==1 || $locations[0]->type!=='country'
                || $locations[0]->code!==$country) throw new RuntimeException('Unexpected zone scope');
            $methods=$zone->get_shipping_methods(true);
            $by=[];
            foreach ($methods as $method) $by[$method->id]=$method;
            if (count($methods)!==2 || !isset($by['free_shipping'],$by['flat_rate'])
                || !($by['free_shipping'] instanceof WC_Shipping_Free_Shipping)
                || !($by['flat_rate'] instanceof WC_Shipping_Flat_Rate))
                throw new RuntimeException('Unexpected shipping methods');
            $free=get_option($by['free_shipping']->get_instance_option_key());
            $flat=get_option($by['flat_rate']->get_instance_option_key());
            if (($free['requires']??null)!=='min_amount' || ($free['min_amount']??null)!=='100000'
                || !in_array($free['ignore_discounts']??null,['yes','no'],true)
                || ($flat['tax_status']??null)!=='none' || ($flat['type']??null)!=='order'
                || ($flat['cost']??null)!=='15000' || ($flat['no_class_cost']??'')!=='')
                throw new RuntimeException('Unexpected shipping terms');
            $zones[$country]=[
                'minimum'=>(int)$free['min_amount'],
                'fee'=>(int)$flat['cost'],
                'before_coupon'=>$free['ignore_discounts']==='yes',
            ];
        }
        $out+=compact('code','end','discount','members','zones');
    }
    $out['finish']=$clock();
    if ($out['finish']<$start || ($op==='audit' && $out['finish'] >= $end*1000))
        throw new RuntimeException('Invalid audit time');
    $body=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/tide.json',$body)!==strlen($body))
        throw new RuntimeException('Missing price output');
},35);
