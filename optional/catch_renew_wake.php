<?php
// Invoked by a temporary copy of the CLI bootstrap, in its own disposable database.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/') exit(1);
$op=$input['op'];
$round=$input['round'];
if (!is_int($round) || $round<0 || $round>3 || !in_array($op,['reset','normal','again','end','inspect'],true)) exit(1);
$end=time()+12;
$out=[];
for ($i=0;$i<8;$i++) {
    $sku='WX-'.(101+$i);
    $id=wc_get_product_id_by_sku($sku);
    $target=(8+$i-2*$round)%8 < 5;
    if ($op==='end') do_action('wc_product_end_scheduled_sale',$id);
    $p=wc_get_product($id);
    if (!$p || !$p->is_type('simple') || $p->get_regular_price()!=='120000' || !$p->is_in_stock()) exit(1);
    if ($op==='reset' || ($op==='normal' && $target) || $op==='again') {
        $on=$op!=='normal';
        $unit=95000-100*$i;
        $p->set_sale_price($on?(string)$unit:'');
        $p->set_date_on_sale_from(!$on?null:($op==='again' && $target ? time()-1 : ($op==='reset' ? time()-120 : $p->get_date_on_sale_from())));
        $p->set_date_on_sale_to(!$on?null:($op==='again'?$end:time()+300));
        $p->set_price((string)($on?$unit:120000));
        $p->save();
    }
    $out[]=[$sku,(int)$p->get_price(),$p->is_on_sale(),$p->get_date_on_sale_from()?->getTimestamp()*1000,$p->get_date_on_sale_to()?->getTimestamp()*1000];
}
ow_reply($out);
