<?php
/** Instrument only the local CLI fixture, keeping guest responses out of the report. */
require_once __DIR__.'/zones.php';
offerwatch_patch_guard();

function perk_check($ok) {
    if (!$ok) throw new RuntimeException('Unexpected synthetic price or store setting');
}

function perk_price(array $row, int $id): int {
    perk_check($row['id']===$id && $row['sku']==='ZONE-PERK' && $row['type']==='simple'
        && $row['is_in_stock'] && $row['is_purchasable'] && !$row['is_on_backorder']
        && $row['prices']['currency_code']==='KRW' && $row['prices']['currency_minor_unit']===0
        && ctype_digit($row['prices']['price']));
    return (int)$row['prices']['price'];
}

function perk_sharing(array $input) {
    perk_check(WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() && get_option('ow_methods')
        && get_option('woocommerce_prices_include_tax')==='no' && get_option('woocommerce_tax_based_on')==='shipping');
    if ($input['op']==='setup') return ow_zones(['op'=>'setup']);
    $id=wc_get_product_id_by_sku('ZONE-PERK');
    $product=wc_get_product($id);
    perk_check($product && $product->is_taxable() && $product->needs_shipping());
    if ($input['op']==='mode') {
        foreach (['shop','cart'] as $kind) {
            perk_check(in_array($input[$kind],['incl','excl'],true));
            update_option("woocommerce_tax_display_$kind",$input[$kind]);
        }
        foreach (['KR','JP'] as $country) {
            ow_zones(['op'=>'set','country'=>$country,'before_coupon'=>$input['before']]);
        }
        return [
            'shop'=>get_option('woocommerce_tax_display_shop'),
            'cart'=>get_option('woocommerce_tax_display_cart'),
            'A'=>ow_zone_rules('KR'),'B'=>ow_zone_rules('JP'),
        ];
    }
    perk_check($input['op']==='guest' && in_array($input['zone'],['A','B'],true));
    require_once __DIR__.'/rest.php';
    $params=$input['zone']==='A' ? ['country'=>'KR','postcode'=>'04524','state'=>''] :
        ['country'=>'JP','postcode'=>'1000001','state'=>'JP13'];
    $params['coupon']=match ($input['policy']) {
        'plain'=>'', 'fixed'=>'save10', 'restricted'=>'private',
    };
    $GLOBALS['perk_seen']=[];
    $result=offerwatch_rest($id,$params);
    return ['display'=>$GLOBALS['perk_seen'],'quote'=>$result];
}

function perk_located(int $id): int {
    $req=new WP_REST_Request('GET', "/wc/store/v1/products/$id");
    $res=rest_do_request($req);
    perk_check($res->get_status()===200);
    $item=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    return perk_price($item,$id);
}
