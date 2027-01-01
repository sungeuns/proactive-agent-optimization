<?php
// This code is injected after all safeguards of the local HTTP cart fixture.
if ($rule=get_option('rp_shipping')) {
    add_filter('woocommerce_package_rates',static function ($rates,$package) use($rule){
        if ($package['destination']['postcode']!==$rule[1]) return $rates;
        foreach($package['contents'] as $item){
            if ($item['data']->get_sku()===$rule[0]) {
                foreach($rates as $rate) $rate->set_cost((float)$rate->get_cost()+$rule[2]);
                break;
            }
        }
        return $rates;
    },90,2);
}
