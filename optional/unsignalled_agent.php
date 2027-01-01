<?php
// Invoked only inside the private WordPress fixture.
require_once __DIR__.'/patch.php';
require_once __DIR__.'/fixture.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() !== 0) exit(1);
$output=[];
$cost=4000;
foreach ($input['items'] as $i) {
    if ($cost!==$i['flat']) {
        $cost=$i['flat'];
        ow_terms(['cost'=>$cost,'threshold'=>100000]);
    }
    $p=wc_get_product(wc_get_product_id_by_sku($i['sku']));
    if (!$p || !$p->is_type('simple')) exit(1);
    $p->set_regular_price((string)$i['regular']);
    $p->set_sale_price($i['regular']>$i['unit']?(string)$i['unit']:'');
    $p->set_price((string)$i['unit']);
    $p->save();
    $GLOBALS['wp_query']=new WP_Query(['post_type'=>'product','p'=>$p->get_id()]);
    if(!have_posts()) exit(1);
    the_post();
    $gen=new WC_Structured_Data();
    $gen->generate_product_data($p);
    ob_start();
    $gen->output_structured_data();
    $output[]=ob_get_clean();
    wp_reset_postdata();
}
ow_reply(['items'=>$output]);
