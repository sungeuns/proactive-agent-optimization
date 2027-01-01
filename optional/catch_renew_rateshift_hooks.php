<?php
// The guarded trial.php also supplies the original standalone guest Store API cart probe.
require __DIR__.'/trial.php';
require __DIR__.'/observer.php';

function rs_setup() {
    rz_need(!get_option('ow_rz_products') && !WC_Shipping_Zones::get_zones());
    foreach (['default_country'=>'KR','currency'=>'KRW','price_num_decimals'=>'0','calc_taxes'=>'no',
        'enable_shipping_calc'=>'yes','allowed_countries'=>'all','ship_to_countries'=>'all',
        'default_customer_address'=>'base','coming_soon'=>'no','enable_coupons'=>'no',
        'shipping_hide_rates_when_free'=>'yes'] as $k=>$v) update_option('woocommerce_'.$k,$v);
    $state=[];
    foreach ([['ZIP',1,'04524',4000],['KR',10,null,5900]] as [$name,$order,$postcode,$amount]) {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name($name);
        $zone->set_zone_order($order);
        $zone->add_location('KR','country');
        if ($postcode) $zone->add_location($postcode,'postcode');
        $zone->save();
        $flat=$zone->add_shipping_method('flat_rate');
        rz_need($flat);
        update_option("woocommerce_flat_rate_{$flat}_settings",[
            'cost'=>(string)$amount,'tax_status'=>'none','type'=>'order']);
        if ($postcode) {
            $free=$zone->add_shipping_method('free_shipping');
            rz_need($free);
            update_option("woocommerce_free_shipping_{$free}_settings",[
                'requires'=>'min_amount','min_amount'=>'100000','ignore_discounts'=>'no']);
            $state=[$zone->get_id(),$flat,$free];
        }
    }
    $products=[];
    foreach (['A'=>89999,'B'=>90000,'C'=>95000,'D'=>100000] as $sku=>$price) {
        $item=new WC_Product_Simple();
        $item->set_sku('RS-'.$sku);
        $item->set_name('Test '.$sku);
        $item->set_status('publish');
        $item->set_tax_status('none');
        $item->set_regular_price((string)$price);
        $item->set_price((string)$price);
        $products[$sku]=$item->save();
        rz_need($products[$sku]);
    }
    rz_need(add_option('ow_rz_products',$products) && add_option('ow_rs_config',$state));
    return ['ok'];
}

function rs_snapshot() {
    $zones=[];
    foreach (WC_Shipping_Zones::get_zones() as $record) {
        $z=new WC_Shipping_Zone($record['zone_id']);
        $loc=[];
        foreach ($z->get_zone_locations() as $entry) $loc[$entry->type]=$entry->code;
        rz_need($loc['country']==='KR');
        $methods=[];
        foreach ($z->get_shipping_methods(true) as $method) {
            rz_need(in_array($method->id,['flat_rate','free_shipping'],true));
            if ($method->id==='flat_rate') {
                $methods[]=['flat',(int)$method->get_option('cost')];
            } else {
                rz_need($method->get_option('requires')==='min_amount');
                $methods[]=['free',(int)$method->get_option('min_amount')];
            }
        }
        $zones[]=[$loc['postcode']??'KR',$methods];
    }
    return [
        'zones'=>$zones,
        'hide'=>get_option('woocommerce_shipping_hide_rates_when_free')==='yes',
        'orders'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>array_merge(array_keys(wc_get_order_statuses()),['wc-checkout-draft'])]))
    ];
}

function rs_rest($id,$instance,$body,$status=200) {
    $req=new WP_REST_Request($body===null?'GET':'PUT',"/wc/v3/shipping/zones/$id/methods/$instance");
    if ($body!==null) {
        $req->set_header('Content-Type','application/json');
        $req->set_body(wp_json_encode($body));
    }
    $response=rest_do_request($req);
    if ($response->get_status()!==$status) throw new RuntimeException('REST status '.$response->get_status());
    return $status;
}

final class RateShiftAjaxStop extends Exception {}

function rs_ajax($zoneId,$methodId,$order) {
    rz_need(has_action('wp_ajax_woocommerce_shipping_zone_methods_save_changes'));
    $_POST=['wc_shipping_zones_nonce'=>wp_create_nonce('wc_shipping_zones_nonce'),'zone_id'=>$zoneId,
        'changes'=>['methods'=>[$methodId=>['method_order'=>$order]]]];
    add_filter('wp_doing_ajax','__return_true');
    add_filter('wp_die_ajax_handler',static fn()=>static function(){throw new RateShiftAjaxStop();});
    ob_start();
    try {
        do_action('wp_ajax_woocommerce_shipping_zone_methods_save_changes');
        throw new RuntimeException('No AJAX response');
    } catch (RateShiftAjaxStop $e) {
        $data=json_decode(ob_get_clean(),true,32,JSON_THROW_ON_ERROR);
        rz_need($data['success']===true);
    }
}

function rs_edit($step) {
    [$zoneId,$flat,$free]=get_option('ow_rs_config');
    if (!in_array($step,['localized','removeLocal'],true)) $zone=new WC_Shipping_Zone($zoneId);
    if ($step!=='denied') {
        wp_set_current_user(get_user_by('login','local-operator')->ID);
        rz_need(current_user_can('manage_woocommerce'));
    }
    $watch=new OfferWatchRateShiftHooks();
    $watch->observe();
    $key="woocommerce_free_shipping_{$free}_settings";
    $status=null;
    switch ($step) {
        case 'denied': $status=rs_rest($zoneId,$free,['order'=>0],401); break;
        case 'read': $status=rs_rest($zoneId,$free,null); break;
        case 'threshold':
        case 'repeat': $status=rs_rest($zoneId,$free,['settings'=>['min_amount'=>'90000']]); break;
        case 'title': update_option($key,array_replace(get_option($key),['title'=>'Special'])); break;
        case 'direct': update_option($key,array_replace(get_option($key),['min_amount'=>'95000'])); break;
        case 'show': update_option('woocommerce_shipping_hide_rates_when_free','no'); break;
        case 'restFree': $status=rs_rest($zoneId,$free,['order'=>0]); break;
        case 'restNoop': $status=rs_rest($zoneId,$free,['order'=>0]); break;
        case 'disabled': $status=rs_rest($zoneId,$free,['enabled'=>false]); break;
        case 'enabled': $status=rs_rest($zoneId,$free,['enabled'=>true]); break;
        case 'ajaxPaid': rs_ajax($zoneId,$free,20); break;
        case 'ajaxFree': rs_ajax($zoneId,$free,0); break;
        case 'helperPaid':
            // A direct call to the controller helper does not dispatch a REST request.
            $method=WC_Shipping_Zones::get_shipping_method($free);
            $controller=new WC_REST_Shipping_Zone_Methods_Controller();
            $request=new WP_REST_Request('PUT');
            $request['order']=20;
            rz_need(!is_wp_error($controller->update_fields($free,$method,$request)));
            break;
        case 'hide': update_option('woocommerce_shipping_hide_rates_when_free','yes'); break;
        case 'countryFirst': $zone->set_zone_order(12); $zone->save(); break;
        case 'postcodeFirst': $zone->set_zone_order(1); $zone->save(); break;
        case 'zoneRename': $zone->set_zone_name('Local'); $zone->save(); break;
        case 'shipping': $status=rs_rest($zoneId,$flat,['settings'=>['cost'=>'4800']]); break;
        case 'unit':
        case 'unitTitle':
            $item=wc_get_product(get_option('ow_rz_products')['B']);
            if ($step==='unit') {
                $item->set_regular_price('96000');
                $item->set_price('96000');
            } else $item->set_name('Test B2');
            $item->save();
            break;
        case 'extra': update_option('ow_rs_extra','1'); break;
        case 'removeExtra': delete_option('ow_rs_extra'); break;
        case 'deleteFree': $zone->delete_shipping_method($free); break;
        case 'restoreFree':
            $new=$zone->add_shipping_method('free_shipping');
            rz_need($new);
            update_option("woocommerce_free_shipping_{$new}_settings",[
                'requires'=>'min_amount','min_amount'=>'100000','ignore_discounts'=>'no']);
            break;
        case 'deleteZone': $zone->delete(); break;
        case 'localized': update_option('ow_rs_local','1'); break;
        case 'removeLocal': delete_option('ow_rs_local'); break;
        default: throw new RuntimeException('Unknown step');
    }
    return ['step'=>$step,'status'=>$status,'events'=>$watch->reasons()];
}

if ($input['op']==='cart' && get_option('ow_rs_extra')) {
    add_action('woocommerce_cart_calculate_fees',static function($cart) {
        if (!$cart->is_empty()) $cart->add_fee('Lab fee',1,false);
    });
}
if ($input['op']==='cart' && get_option('ow_rs_local')) {
    add_action('woocommerce_cart_calculate_fees',static function($cart) {
        if (WC()->customer->get_shipping_postcode()!=='63122') return;
        foreach ($cart->get_cart() as $entry) {
            if ($entry['data']->get_sku()==='RS-B') $cart->add_fee('Limited fee',1,false);
        }
    });
}
ow_reply(match ($input['op']) {
    'setup'=>rs_setup(),
    'cart'=>rz_probe($input+['hook'=>null,'unit'=>1]),
    'snapshot'=>rs_snapshot(),
    'edit'=>rs_edit($input['step']),
});
