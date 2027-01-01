<?php
/** Public test campaigns only. Runs inside the temporary WordPress CLI installation. */
require_once __DIR__.'/fixture.php';
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function pk_check($test) {
    if (!$test) throw new RuntimeException("Unexpected synthetic coupon setup");
}

function pk_read($id,$product,$other) {
    $coupon=new WC_Coupon($id);
    $code=$coupon->get_code();
    pk_check($coupon->get_status()==='publish' && preg_match('/^perk(0[1-9]|1[0-2])$/D',$code));
    $ids=$coupon->get_product_ids();
    pk_check(in_array($ids,[[$product],[$other]],true));
    $kind=$coupon->get_discount_type();
    pk_check(in_array($kind,['fixed_cart','percent'],true));
    return ['code'=>$code,'sku'=>$ids===[$product]?'LAMP':'OTHER','minimum'=>(int)$coupon->get_minimum_amount(),
        'kind'=>$kind,'amount'=>(int)$coupon->get_amount(),'free'=>$coupon->get_free_shipping()];
}

function pk_run($input) {
    $methods=get_option('ow_methods');
    $method='woocommerce_free_shipping_'.$methods['free_shipping'].'_settings';
    $free=get_option($method);
    $flat=get_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings');
    if ($input['op']==='prepare') {
        $free['requires']='either';
        update_option($method,$free);
        WC_Cache_Helper::get_transient_version('shipping',true);
        return ['ready'=>true];
    }
    pk_check($free['requires']==='either' && $free['ignore_discounts']==='no' && (int)$free['min_amount']===100000 && (int)$flat['cost']===15000);
    $product=wc_get_product_id_by_sku('LAMP');
    $other=wc_get_product_id_by_sku('OTHER');
    pk_check($product>0 && $other>0 && $product!==$other);
    if ($input['op']==='refresh') {
        $rows=[];
        foreach ($input['ids'] as $i=>$id) {
            $row=pk_read($id,$product,$other);
            pk_check($row['code']===sprintf("perk%02d",$i+1) && $id==(int)get_option("ow_lab_".$row['code']));
            $rows[]=$row;
        }
        return ['coupons'=>$rows];
    }
    if ($input['op']==='stop') {
        foreach ($input['ids'] as $id) {
            $c=new WC_Coupon($id);
            pk_check(str_starts_with($c->get_code(),'perk'));
            $c->set_status('draft');
            $c->save();
        }
        return ['draft'=>count($input['ids'])];
    }
    if ($input['op']==='issue') {
        $ids=[];
        foreach ($input['coupons'] as $index=>$rule) {
            $code=$rule['code'];
            pk_check($code===sprintf("perk%02d",$index+1) && $index<12);
            $id=get_option("ow_lab_".$code);
            $c=new WC_Coupon($id?:0);
            $c->set_code($code);
            $c->set_status('publish');
            $c->set_individual_use(true);
            $c->set_discount_type($rule['kind']);
            $c->set_amount((string)$rule['amount']);
            $c->set_product_ids([$rule['sku']==='LAMP'?$product:$other]);
            $c->set_minimum_amount((string)$rule['minimum']);
            $c->set_free_shipping($rule['free']);
            $c->set_usage_limit(0);
            $c->set_usage_count(0);
            $c->set_email_restrictions([]);
            $c->set_date_expires($input['until']);
            $id=$c->save();
            update_option("ow_lab_".$code,$id);
            $ids[]=$id;
        }
        $coupons=array_map(static fn($id)=>pk_read($id,$product,$other),$ids);
        if ($input['later']!=='none') {
            $c=new WC_Coupon($ids[0]);
            switch ($input['later']) {
                case 'spent': $c->set_usage_limit(1); $c->set_usage_count(1); break;
                case 'member': $c->set_email_restrictions(['member@example.invalid']); break;
                case 'added': $c->set_free_shipping(true); break;
                case 'removed': $c->set_free_shipping(false); break;
                default:throw new RuntimeException('Invalid control');
            }
            $c->save();
        }
        $p=wc_get_product($product);
        pk_check($p->is_in_stock() && $p->get_price()==='110000');
        return ['ids'=>$ids,'coupons'=>$coupons,'price'=>(int)$p->get_price(),'shipping'=>(int)$flat['cost'],'threshold'=>(int)$free['min_amount']];
    }
    throw new RuntimeException('Unknown coupon step');
}
