<?php
/** Two synthetic public disclosures in the disposable CLI store only. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function rs_check($ok) {
    if (!$ok) throw new RuntimeException('Unexpected local coupon setup');
}

// No caller-supplied code, product, URL, recipient or arbitrary coupon lookup.
function rs_rules() {
    return ['save10'=>strtotime('2035-02-01 UTC'),'one'=>strtotime('2036-02-01 UTC')];
}

function rs_allow($code) {
    rs_check(isset(rs_rules()[$code]));
    $id=(int)get_option('rs_source_'.$code);
    $product=(int)get_option('rs_source_item');
    rs_check($id>0 && $product>0);
    return ['coupon'=>$id,'product'=>$product,'code'=>$code];
}

function rs_read($permit) {
    if (!$permit) return null;
    $code=$permit['code'];
    if ($permit!==rs_allow($code)) return null;
    $id=$permit['coupon'];
    $pid=$permit['product'];
    if (get_post_status($id)!=='publish' || get_post_status($pid)!=='publish') return null;
    $item=wc_get_product($pid);
    $c=new WC_Coupon($id);
    $date=$c->get_date_expires();
    $methods=get_option('ow_methods');
    $free=get_option('woocommerce_free_shipping_'.$methods['free_shipping'].'_settings');
    $flat=get_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings');
    if (!$item || !$item->is_type('simple') || $item->get_sku()!=='LAMP' ||
        !$item->is_purchasable() || !$item->is_in_stock() || $item->get_price()!=='110000' ||
        $item->is_virtual() || $item->get_tax_status()!=='none' ||
        $free['requires']!=='either' || $free['ignore_discounts']!=='no' ||
        $free['min_amount']!=='100000' || $flat['cost']!=='15000' || $flat['tax_status']!=='none' ||
        $c->get_id()!==$id || $c->get_code()!==$code || $c->get_product_ids()!==[$pid] ||
        !$c->get_individual_use() || $c->get_email_restrictions() || $c->get_usage_limit_per_user() ||
        $c->get_usage_limit() || $c->get_limit_usage_to_x_items() || $c->get_exclude_sale_items() ||
        $c->get_excluded_product_ids() || $c->get_excluded_product_categories() ||
        $c->get_product_categories() || $c->get_maximum_amount() ||
        !$date || $date->getTimestamp()<=time() || $date->getTimestamp()!==rs_rules()[$code] ||
        !in_array($c->get_discount_type(),['fixed_cart','percent'],true) ||
        !ctype_digit((string)$c->get_amount()) || !ctype_digit((string)$c->get_minimum_amount()) ||
        $c->get_amount()<=0 || $c->get_amount()>=($c->get_discount_type()==='percent'?100:110000)) return null;
    $sku='LAMP';
    $rule=['code'=>$code,'sku'=>$sku,'kind'=>$c->get_discount_type(),'amount'=>(int)$c->get_amount(),
        'minimum'=>(int)$c->get_minimum_amount(),'free'=>$c->get_free_shipping()];
    return ['public_approved'=>true,'sku'=>$sku,'price'=>(int)$item->get_price(),
        'shipping'=>(int)$flat['cost'],'threshold'=>(int)$free['min_amount'],
        'until'=>gmdate('Y-m-d\TH:i:s\Z',$date->getTimestamp()),'coupons'=>[$rule]];
}

function rs_prepare() {
    rs_check(!get_option('rs_source_item'));
    $methods=get_option('ow_methods');
    $method='woocommerce_free_shipping_'.$methods['free_shipping'].'_settings';
    $free=get_option($method);
    $free['requires']='either';
    update_option($method,$free);
    WC_Cache_Helper::get_transient_version('shipping',true);
    $pid=wc_get_product_id_by_sku('LAMP');
    update_option('rs_source_item',$pid);
    foreach (rs_rules() as $code=>$end) {
        $c=new WC_Coupon($code);
        rs_check($c->get_id()>0);
        $c->set_individual_use(true);
        $c->set_product_ids([$pid]);
        $c->set_minimum_amount(1000);
        $c->set_amount($code==='save10'?15000:20000);
        $c->set_date_expires($end);
        $c->set_description('INTERNAL-NOTE');
        update_option('rs_source_'.$code,$c->save());
    }
}

// Simulate ordinary WooCommerce saves, sometimes several in one explicit batch.
function rs_change($name,$code) {
    $c=new WC_Coupon(rs_allow($code)['coupon']);
    switch ($name) {
        case 'add': $c->set_free_shipping(true); break;
        case 'remove': $c->set_free_shipping(false); break;
        case 'note': $c->set_description('SECOND-NOTE'); break;
        case 'small': $c->set_amount(10000); break;
        case 'large': $c->set_amount(25000); break;
        case 'raise': $c->set_minimum_amount(110001); break;
        case 'lower': $c->set_minimum_amount(110000); break;
        case 'other': $c->set_product_ids([wc_get_product_id_by_sku('OTHER')]); break;
        case 'restore': $c->set_product_ids([wc_get_product_id_by_sku('LAMP')]); break;
        case 'restrict': $c->set_email_restrictions(['local@example.invalid']); break;
        case 'lift': $c->set_email_restrictions([]); break;
        case 'expire': $c->set_date_expires(time()-60); break;
        case 'extend': $c->set_date_expires(rs_rules()[$code]); break;
        case 'personal': $c=new WC_Coupon('private'); $c->set_amount(5000); break;
        case 'second': $c=new WC_Coupon('one'); $c->set_amount(21000); break;
        default: throw new RuntimeException('Unknown test mutation');
    }
    $c->save();
}

function rs_run($input) {
    rs_check(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0);
    $state=get_option('rs_export',['permit'=>null,'last'=>null,'revision'=>0]);
    $op=$input['op'];
    if ($op==='prepare') rs_prepare();
    if ($op==='approve') $state['permit']=rs_allow($input['code']);
    if ($op==='withdraw') $state['permit']=null;
    $permit=$state['permit'];
    $touched=0;
    $saves=0;
    $eager=[];
    $prior=$state['last'];
    add_action('woocommerce_update_coupon',static function($id) use ($permit,&$touched,&$saves,&$prior,&$eager) {
        $saves++;
        if (!$permit || $id!==$permit['coupon']) return;
        $touched++;
        // Counterfactual only. No intermediate revision is persisted or released.
        $snapshot=rs_read($permit);
        if ($snapshot!==$prior) $eager[]=$snapshot;
        $prior=$snapshot;
    },10,1);
    foreach ($input['edits'] as $edit) rs_change($edit,$input['code']);
    // The caller owns the edit boundary. Re-read once even on a tick or withdrawal.
    $final=rs_read($permit);
    if (!$final) $state['permit']=null;
    $action='quiet';
    if ($state['last']!==$final) {
        $action=$final?'publish':'retire';
        $state['last']=$final;
        $state['revision']++;
    }
    update_option('rs_export',$state,false);
    $obsolete=count(array_filter($eager,static fn($x)=>$x!==$final));
    return compact('saves','touched','obsolete','action')+['immediate'=>count($eager),
        'revision'=>$state['revision'],'doc'=>$action==='publish'?$final:null];
}
