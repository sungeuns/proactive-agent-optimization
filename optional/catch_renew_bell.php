<?php
// Disposable local WooCommerce store only. Store the last regular observation outside the product.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() !== 0
    || wp_get_environment_type() !== 'local' || WC_VERSION !== '11.4.1') exit(1);
function stamp(): int {return (int)floor(microtime(true)*1000);}
function key_of($sku) {return 'ow_bell_'.$sku;}
add_action('woocommerce_after_product_object_save',static function($p){
    if (!$p instanceof WC_Product_Simple) return;
    $id=$p->get_id();
    $f=wc_get_product($id);
    if (!$f || !preg_match('/^WX-1(0[1-9]|1[0-6])$/D',$f->get_sku())
        || $f->get_status()!=='publish' || !$f->is_in_stock() || !$f->is_visible()
        || $f->get_sale_price('edit')!=='' || $f->get_date_on_sale_from('edit')
        || $f->get_date_on_sale_to('edit') || $f->is_on_sale()
        || $f->get_price()!=='120000' || $f->get_regular_price()!==$f->get_price()
        || get_post_meta($id,'_price',true)!==$f->get_price())return;
    update_option(key_of($f->get_sku()),[stamp(),(int)$f->get_price()],false);
},20);
$role=$input['op'];
$end=$input['until'];
$mask=$input['mask'];
if (!in_array($role,['reset','regular','deal','read'],true) || !is_int($end) || !is_int($mask)) exit(1);
$started=stamp();
$from=time()-1;
$out=[];
for($i=0;$i<16;$i++){
    $sku='WX-'.(101+$i);
    $id=wc_get_product_id_by_sku($sku);
    $unit=95000-100*$i;
    if (!$id && $role==='reset' && $i>=8) $id=ow_item(new WC_Product_Simple(),['sku'=>$sku,'regular'=>120000,'price'=>$unit]);
    $p=wc_get_product($id);
    if (!$p || !$p->is_type('simple') || $p->get_regular_price()!=='120000' || $p->get_sku()!==$sku) exit(1);
    if ($role==='reset' || $role==='deal' || ($role==='regular' && ($mask & (1<<$i)))) {
        $on=$role==='deal' || ($role==='reset' && !($mask & (1<<$i)));
        $p->set_sale_price($on?(string)$unit:'');
        $p->set_date_on_sale_from($on?$from:null);
        $p->set_date_on_sale_to($on?$end:null);
        $p->set_price((string)($on?$unit:120000));
        $p->save();
    }
    $out[]=[$sku,(int)$p->get_price(),$p->is_on_sale(),$p->get_date_on_sale_from()?->getTimestamp()*1000,
        $p->get_date_on_sale_to()?->getTimestamp()*1000,...get_option(key_of($sku),[0,0])];
}
ow_reply([$started,stamp(),$out]);
