<?php
// Helpers for the disposable WordPress installation only. No HTTP listener.
shelf_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() &&
    WP_HOME==='http://offerwatch.invalid' && !wp_using_ext_object_cache());

function lb_write(array $ids, array $args): array {
    $state=tb_write($ids,$args);
    lotbell_write($ids,$args['rule']);
    shelf_need(!get_current_user_id());
    return $state;
}

function lb_seller(array $ids): array {
    shelf_need(wp_cache_flush() && !get_current_user_id());
    $product=lotbell_product($ids);
    shelf_need(!get_current_user_id() && wp_cache_flush());
    $pair=$variations=[];
    foreach (TB_SKUS as $sku) {
        $item=wc_get_product($ids[$sku]);
        shelf_need($item instanceof WC_Product_Variation && $item->get_sku()===$sku &&
            $item->get_parent_id()===$ids['OW-BED'] && $item->get_id()===$ids[$sku]);
        $pair[]=$item;
        $variations[]=['id'=>$item->get_id(),'parent_id'=>$item->get_parent_id(),'sku'=>$sku];
    }
    $stock=twinbell_read(...$pair);
    return compact('product','variations','stock');
}
