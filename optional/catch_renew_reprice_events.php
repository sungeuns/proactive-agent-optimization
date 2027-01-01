<?php
// Loaded only after the temporary WooCommerce fixture's guards and helper definitions.
require __DIR__.'/addon.php';

function rs_edit($step) {
    global $wpdb;
    $start=$wpdb->num_queries;
    $new=new OfferWatchRepriceEvents();
    $new->observe();
    $new->observe();
    $setup=$wpdb->num_queries-$start;
    $old=new OfferWatchRateShiftHooks();
    $old->observe();
    $prior=null;
    if (in_array($step,['flush','helperFreeFlush','helperPaidFlush'],true)) {
        wp_set_current_user(get_user_by('login','local-operator')->ID);
        rz_need(current_user_can('manage_woocommerce'));
        if ($step!=='flush') {
            [,,$free]=get_option('ow_rs_config');
            $request=new WP_REST_Request('PUT');
            $request['order']=$step==='helperFreeFlush'?0:20;
            $controller=new WC_REST_Shipping_Zone_Methods_Controller();
            rz_need(!is_wp_error($controller->update_fields($free, WC_Shipping_Zones::get_shipping_method($free),$request)));
        }
        $prior=$new->reasons();
        WC_Cache_Helper::get_transient_version('shipping',true);
    } elseif (str_starts_with($step,'ext_')) {
        wp_set_current_user(get_user_by('login','local-operator')->ID);
        rz_need(current_user_can('manage_woocommerce'));
        $was=get_option('ow_reprice_rule',null);
        // The fee extension, unlike the observer, knows what was edited and where.
        $next=match ($step) {
            'ext_first'=>['RS-A','04524'],
            'ext_move'=>['RS-C','63122'],
            'ext_area'=>['*','63122'],
            'ext_product'=>['RS-D','*'],
            'ext_hidden'=>['RS-D','04524'],
            'ext_bad'=>['RS-C','04524'],
            'ext_tooNarrow'=>['*','04524'],
            'ext_clear','ext_silentClear','ext_badClear','ext_restore'=>null,
            'ext_repeat'=>$was,
        };
        $changed=$next===null ? delete_option('ow_reprice_rule') : update_option('ow_reprice_rule',$next);
        rz_need($changed===($step!=='ext_repeat'));
        if ($step==='ext_bad' || $step==='ext_badClear') {
            do_action('offerwatch_guest_fee_changed',false,null);
        } elseif ($step==='ext_tooNarrow') {
            do_action('offerwatch_guest_fee_changed','RS-A','04524');
        } elseif ($step!=='ext_hidden' && $step!=='ext_silentClear') {
            foreach ([$was,$next] as $scope) if ($scope) {
                do_action('offerwatch_guest_fee_changed',...$scope);
                do_action('offerwatch_guest_fee_changed',...$scope);
            }
        }
    } else {
        $legacy=rs_original_edit($step);
        rz_need($legacy['events']===$old->reasons());
        if ($step==='extra' || $step==='removeExtra') {
            rz_need((bool)get_option('ow_rs_extra')===($step==='extra'));
            do_action('offerwatch_guest_fee_changed','*','*');
        }
        if ($step==='localized' || $step==='removeLocal') {
            rz_need((bool)get_option('ow_rs_local')===($step==='localized'));
            do_action('offerwatch_guest_fee_changed','RS-B','63122');
        }
    }
    $start=$wpdb->num_queries;
    $reasons=$new->reasons();
    $scopes=$new->scopes();
    $read=$wpdb->num_queries-$start;
    return compact('step','prior','reasons','scopes','setup','read')+
        ['events'=>$old->reasons(),'status'=>$legacy['status']??null];
}

if ($input['op']==='cart' && ($rule=get_option('ow_reprice_rule'))) {
    add_action('woocommerce_cart_calculate_fees',static function($cart) use($rule) {
        [$sku,$area]=$rule;
        if ($area!=='*' && $area!==WC()->customer->get_shipping_postcode()) return;
        foreach ($cart->get_cart() as $entry) {
            if ($sku==='*' || $sku===$entry['data']->get_sku()) {
                $cart->add_fee('Second extension',2,false);
                return;
            }
        }
    });
}
