<?php
/** Reimport only a synthetic SKU and the two dates in a disposable store. */

function offerwatch_patch_guard(): void {
    $dir = getenv('OW_LAB');
    if (PHP_SAPI !== 'cli' || !$dir || $dir !== getcwd() || !defined('WC_ABSPATH')
        || ABSPATH !== $dir . '/wordpress/' || !did_action('wp_loaded')
        || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== "localhost:$dir/store.sock") {
        throw new RuntimeException('Expected the disposable local store');
    }
}

/** Prepare two inventory controls separately from the date-only update. */
function offerwatch_patch_inventory(): array {
    offerwatch_patch_guard();
    foreach (['OW-DATE-OFFSET_MINUTES' => 0, 'OW-DATE-HALF_SECONDS' => 7] as $sku => $qty) {
        $p = wc_get_product(wc_get_product_id_by_sku($sku));
        if (!$p || !$p->is_type('simple') || $p->get_status('edit') !== 'draft'
            || $p->get_sku('edit') !== $sku || $p->get_manage_stock('edit')) {
            throw new RuntimeException('Missing inventory control draft');
        }
        $p->set_manage_stock(true);
        $p->set_stock_quantity($qty);
        $p->set_stock_status($qty ? 'instock' : 'outofstock');
        $p->save();
    }
    return ['prepared' => 2];
}

function offerwatch_patch_read(array $skus): array {
    wp_cache_flush();
    $utc = static fn($d) => $d ? gmdate('Y-m-d\TH:i:s\Z', $d->getTimestamp()) : null;
    $rows = [];
    foreach ($skus as $sku) {
        $id = wc_get_product_id_by_sku($sku);
        if (!$id) {
            $rows[$sku] = null;
            continue;
        }
        $p = new WC_Product_Simple($id);
        $rows[$sku] = [
            'dates' => [$utc($p->get_date_on_sale_from('edit')), $utc($p->get_date_on_sale_to('edit'))],
            'terms' => [
                'id' => $id,
                'sku' => $p->get_sku('edit'),
                'name' => $p->get_name('edit'),
                'status' => $p->get_status('edit'),
                'regular_price' => $p->get_regular_price('edit'),
                'sale_price' => $p->get_sale_price('edit'),
                'manage_stock' => $p->get_manage_stock('edit'),
                'stock_quantity' => $p->get_stock_quantity('edit'),
                'stock_status' => $p->get_stock_status('edit'),
                'backorders' => $p->get_backorders('edit'),
            ],
        ];
    }
    return $rows;
}

function offerwatch_patch(array $input): array {
    offerwatch_patch_guard();
    if ($input === ['prepare_inventory' => true]) {
        return offerwatch_patch_inventory();
    }
    require_once ABSPATH . 'wp-admin/includes/class-wp-importer.php';
    require_once WC_ABSPATH . 'includes/import/class-wc-product-csv-importer.php';
    $mapping = [
        'SKU' => 'sku',
        'Date sale price starts' => 'date_on_sale_from',
        'Date sale price ends' => 'date_on_sale_to',
    ];
    $csv = $input['csv'] ?? null;
    if (!is_string($csv) || strlen($csv) > 4096 || !str_ends_with($csv, "\n")) {
        throw new RuntimeException('Expected a small canonical test projection');
    }
    $lines = explode("\n", substr($csv, 0, -1));
    if (array_shift($lines) !== implode(',', array_keys($mapping)) || !$lines) {
        throw new RuntimeException('Unexpected date header or missing controls');
    }
    $stamp = '20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ';
    $seen = [];
    foreach ($lines as $line) {
        if (!preg_match("/^(OW-DATE-[A-Z_]{1,40}),$stamp,(?:$stamp)?$/D", $line, $m)
            || isset($seen[$m[1]])) {
            throw new RuntimeException('Unexpected synthetic projection');
        }
        $seen[$m[1]] = true;
    }
    $skus = array_keys($seen);
    $before = offerwatch_patch_read($skus);
    foreach ($before as $sku => $row) {
        if ($row === null ? $sku !== 'OW-DATE-UNKNOWN' : $row['terms']['status'] !== 'draft') {
            throw new RuntimeException('Expected seeded control drafts');
        }
    }
    $dir = sys_get_temp_dir() . '/ow-patch-' . bin2hex(random_bytes(12));
    if (!mkdir($dir, 0700)) {
        throw new RuntimeException('Cannot prepare local patch');
    }
    $file = $dir . '/patch.csv';
    try {
        // Import the converter's exact bytes, including any empty end cell.
        if (file_put_contents($file, $csv) !== strlen($csv)) {
            throw new RuntimeException('Incomplete local patch');
        }
        $loader = new WC_Product_CSV_Importer($file, [
            'mapping' => $mapping,
            'update_existing' => true,
            'parse' => true,
            'prevent_timeouts' => false,
        ]);
        $result = $loader->import();
    } finally {
        if (is_file($file)) {
            unlink($file);
        }
        rmdir($dir);
    }
    $counts = [];
    foreach (['updated', 'imported', 'imported_variations', 'skipped', 'failed', 'warnings'] as $key) {
        $counts[$key] = count($result[$key] ?? []);
    }
    $after = offerwatch_patch_read($skus);
    return compact('counts', 'before', 'after') + ['updated_ids' => $result['updated']];
}
