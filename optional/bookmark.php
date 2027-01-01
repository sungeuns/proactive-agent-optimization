<?php
// Loaded after url_woo.php's checks, only inside the temporary store.
if (PHP_SAPI!=='cli' || !function_exists('offerwatch_patch_guard')) exit(1);
offerwatch_patch_guard();
if ($input['op']==='theme') {
    $theme=$input['theme'];
    if (!in_array($theme,['ipsum','twentytwentyfive','twentytwentyfour','twentytwentythree'],true)) exit(1);
    switch_theme($theme);
    update_option('woocommerce_calc_taxes','no');
    ow_reply(['theme'=>wp_get_theme()->get_stylesheet()]);
}
if (in_array($input['op'],['move','hide'],true)) {
    $product=wc_get_product($input['id']);
    if (!$product || $product->get_sku()!=='L-BULK001') exit(1);
    if ($input['op']==='move') $product->set_slug('light-moved');
    else $product->set_status('draft');
    $product->save();
    ow_reply(['id'=>$product->get_id(),'url'=>$product->get_permalink()]);
}
if ($input['op']==='install_allowance') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    $loaded=[];
    foreach(['offerwatch-delivery','offerwatch-allowance'] as $name){
        $file="$name/$name.php";
        $result=activate_plugin($file);
        if (is_wp_error($result) || !is_plugin_active($file)) exit(1);
        $loaded[]=$name;
    }
    ow_reply($loaded);
}
