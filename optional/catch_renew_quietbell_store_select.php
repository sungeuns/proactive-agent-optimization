<?php
// Inserted into the same private no-external-cache lab used by the paired trial.
function qb_selective(): array {
    static $last=null, $totals=null;
    $state=[qb_fields(),qb_reservations(false)];
    $refresh=$state!==$last;
    if ($refresh) {
        shelf_need(!wp_using_ext_object_cache() && wp_cache_flush());
        $rows=lcs_products();
        $totals=[];
        foreach (['04524','63122'] as $zone) {
            foreach (['OW-Q','OW-S'] as $sku) $totals[]=$rows['seller'][$sku]['quote'][$zone];
        }
        $last=$state;
    }
    return compact('refresh','totals');
}
