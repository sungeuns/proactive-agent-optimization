<?php
/** Exercise only the three synthetic products in an isolated CLI store. */
function offerwatch_window(array $input): array {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    if ($input === ['tick'=>true]) {
        wc_scheduled_sales();
        return ['completed'=>time()];
    }
    $rows = $input['rows'] ?? [];
    if (array_keys($rows) !== ['MINUTE','SECOND','UTC']) throw new RuntimeException('Wrong sample');
    require_once ABSPATH.'wp-admin/includes/class-wp-importer.php';
    require_once WC_ABSPATH.'includes/import/class-wc-product-csv-importer.php';
    $columns = [
        'SKU'=>'sku',
        'Date sale price starts'=>'date_on_sale_from',
        'Date sale price ends'=>'date_on_sale_to',
    ];
    $file = getcwd().'/window.csv';
    $out = fopen($file,'xb');
    fputcsv($out, array_keys($columns), ',', '"', '');
    foreach ($rows as $sku => $pair) {
        if (count($pair)!==2 || !wc_get_product_id_by_sku($sku)) throw new RuntimeException('Missing product');
        foreach ($pair as $time) {
            if (!is_string($time) || !preg_match('/^20\d\d-\d\d-\d\dT\d\d:\d\d(:00)?(Z|\+09:00)$/D',$time)) {
                throw new RuntimeException('Unexpected timestamp');
            }
        }
        fputcsv($out,[$sku,...$pair], ',', '"', '');
    }
    fclose($out);
    $loader = new WC_Product_CSV_Importer($file, [
        'mapping'=>$columns, 'update_existing'=>true, 'parse'=>true,'prevent_timeouts'=>false
    ]);
    $result = $loader->import();
    if (count($result['updated'])!==3 || $result['failed'] || $result['skipped']) {
        throw new RuntimeException('Unexpected import');
    }
    return offerwatch_patch_read(array_keys($rows));
}
