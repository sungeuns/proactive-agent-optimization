<?php
// Local synthetic catalog changes. The plugin never receives the plan or budget.
if ( PHP_SAPI !== 'cli' || 'peak' !== $role || ! defined( 'ABSPATH' ) ||
    ! WP_HTTP_BLOCK_EXTERNAL || ! DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' ) exit(1);
require_once __DIR__ . '/woo/patch.php';
offerwatch_patch_guard();
$op=$input['op'];
$id=10;
if ($op==='apply') {
    $unit=$input['unit'];
    $fee=$input['fee'];
    if (!is_int($unit)||$unit<90000||$unit>110000||!is_int($fee)||$fee<0||$fee>20000) exit(1);
    require_once __DIR__ . '/woo/fixture.php';
    wp_set_current_user(get_user_by('login','lead-manager')->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
    $p=wc_get_product($id);
    if (!$p||$p->get_sku()!=='LOC01') exit(1);
    if ((int)$p->get_price()!==$unit) {
        $p->set_sale_price((string)$unit);
        $p->save();
    }
    $rule=ow_terms(['cost'=>$fee,'threshold'=>200000]);
    ow_reply(['unit'=>(int)wc_get_product($id)->get_price(),'rule'=>$rule]);
}
$test=$input['test']??'';
$rules=['items'=>[$id=>$test==='sku'?'other':'LOC01'],'profile'=>'KR-single-no-extras-v1',
    'until'=>$test==='ended'?1:$input['until'],'series'=>$test==='series'?'Different':'ShopTrial'];
if ($input['mode']!=='plain') $rules['history']=$input['mode'];
define('OFFERWATCH_TAG',$rules);
if ($op==='publish') {
    $rev=OfferWatch\Tag\publish_history($id,$input['prev']);
    ow_reply(['revision'=>$rev]);
}
if ($op!=='read') exit(1);
$role='tag';
$input=['op'=>'page','id'=>$id,'card'=>true,'test'=>'off'];
require __DIR__.'/lantern_tag.php';
