<?php
/** Date round-trip controls for an isolated, disposable WooCommerce CLI installation. */

function offerwatch_dates(array $extra = []): array {
    if (PHP_SAPI !== 'cli' || !defined('WC_ABSPATH') || !did_action('wp_loaded')
        || !getenv('OW_LAB') || ABSPATH !== getenv('OW_LAB') . '/wordpress/'
        || !defined('WP_HOME') || WP_HOME !== 'http://offerwatch.invalid') {
        throw new RuntimeException('Expected the disposable local store');
    }
    require_once ABSPATH . 'wp-admin/includes/class-wp-importer.php';
    require_once WC_ABSPATH . 'includes/import/class-wc-product-csv-importer.php';

    // Each row includes two independent UTC expectations. Never format the
    // input through the code under test to construct its expected time.
    $start = '2030-01-02T01:00:00Z';
    $end = '2030-01-02T03:00:00Z';
    // Midnight, end of day, 10:00 and noon in each January store.
    $local = [
        'Asia/Seoul' => ['01T15:00:00', '02T14:59:59', '02T01:00:00', '02T03:00:00'],
        'UTC' => ['02T00:00:00', '02T23:59:59', '02T10:00:00', '02T12:00:00'],
        'America/New_York' => ['02T05:00:00', '03T04:59:59', '02T15:00:00', '02T17:00:00'],
        'Europe/Paris' => ['01T23:00:00', '02T22:59:59', '02T09:00:00', '02T11:00:00'],
        'Asia/Kolkata' => ['01T18:30:00', '02T18:29:59', '02T04:30:00', '02T06:30:00'],
    ];
    $zone = wp_timezone_string();
    if (!isset($local[$zone]) || count($extra) > 128) {
        throw new RuntimeException('Unrecognized test panel');
    }
    [$midnight, $last, $ten, $noon] = array_map(static fn($t) => '2030-01-' . $t . 'Z', $local[$zone]);
    $fixtures = [
        'date_only' => ['2030-01-02', '2030-01-02', $midnight, $last],
        'local_seconds' => ['2030-01-02 10:00:00', '2030-01-02 12:00:00', $ten, $noon],
        'offset_seconds' => ['2030-01-02T10:00:00+09:00', '2030-01-02T12:00:00+09:00', $start, $end],
        'offset_minutes' => ['2030-01-02T10:00+09:00', '2030-01-02T12:00+09:00', $start, $end],
        'unix_seconds' => ['1893546000', '1893553200', $start, $end],
        'no_end' => ['2030-01-02 10:00:00', '', $ten, null],
        'z_seconds' => ['2030-01-02T01:00:00Z', '2030-01-02T03:00:00Z', $start, $end],
        'z_minutes' => ['2030-01-02T01:00Z', '2030-01-02T03:00Z', $start, $end],
        'zero_seconds' => ['2030-01-02T01:00:00+00:00', '2030-01-02T03:00:00+00:00', $start, $end],
        'zero_minutes' => ['2030-01-02T01:00+00:00', '2030-01-02T03:00+00:00', $start, $end],
        'half_seconds' => ['2030-01-02T06:30:00+05:30', '2030-01-02T08:30:00+05:30', $start, $end],
        'half_minutes' => ['2030-01-02T06:30+05:30', '2030-01-02T08:30+05:30', $start, $end],
        'compact_seconds' => ['2030-01-02T06:30:00+0530', '2030-01-02T08:30:00+0530', $start, $end],
        'compact_minutes' => ['2030-01-02T06:30+0530', '2030-01-02T08:30+0530', $start, $end],
        'summer_seconds' => ['2030-07-02T10:00:00-04:00', '2030-07-02T12:00:00-04:00', '2030-07-02T14:00:00Z', '2030-07-02T16:00:00Z'],
        'summer_minutes' => ['2030-07-02T10:00-04:00', '2030-07-02T12:00-04:00', '2030-07-02T14:00:00Z', '2030-07-02T16:00:00Z'],
    ];
    foreach ($extra as $label => $row) {
        if (!is_string($label) || !preg_match('/^[a-z][a-z0-9_]{0,39}$/D', $label) || isset($fixtures[$label])
            || !is_array($row) || !array_is_list($row) || count($row) !== 4) {
            throw new RuntimeException('Expected an extra named synthetic date pair');
        }
        foreach ($row as $i => $value) {
            if (($i === 3 && $value === null) || ($i === 1 && $value === '')) {
                continue;
            }
            $pattern = $i < 2 ? '/^[0-9][0-9 T:+Z-]{1,38}$/D' : '/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/D';
            if (!is_string($value) || !preg_match($pattern, $value)) {
                throw new RuntimeException('Invalid synthetic test date');
            }
        }
        $fixtures[$label] = $row;
    }
    $mapping = [
        'SKU' => 'sku',
        'Name' => 'name',
        'Published' => 'published',
        'Regular price' => 'regular_price',
        'Sale price' => 'sale_price',
        'Date sale price starts' => 'date_on_sale_from',
        'Date sale price ends' => 'date_on_sale_to',
    ];
    $dir = sys_get_temp_dir() . '/ow-import-' . bin2hex(random_bytes(12));
    if (!mkdir($dir, 0700)) {
        throw new RuntimeException('Cannot prepare local import');
    }
    $file = $dir . '/dates.csv';
    try {
        $stream = fopen($file, 'xb');
        if (!$stream) {
            throw new RuntimeException('Cannot open local import');
        }
        try {
            fputcsv($stream, array_keys($mapping), ',', '"', '');
            foreach ($fixtures as $label => [$from, $to]) {
                $sku = 'OW-DATE-' . strtoupper($label);
                fputcsv($stream, [$sku, $sku, '-1', '900000', '700000', $from, $to], ',', '"', '');
            }
        } finally {
            fclose($stream);
        }
        $loader = new WC_Product_CSV_Importer($file, [
            'mapping' => $mapping,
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
    if (count($result['imported']) !== count($fixtures) || $result['failed']
        || $result['skipped'] || $result['updated'] || !empty($result['warnings'])) {
        throw new RuntimeException('Incomplete date import');
    }

    $cases = [];
    $utc = static function ($date): ?string {
        return $date ? gmdate('Y-m-d\TH:i:s\Z', $date->getTimestamp()) : null;
    };
    foreach ($result['imported'] as $id) {
        $product = new WC_Product_Simple($id);
        $label = strtolower(substr($product->get_sku('edit'), strlen('OW-DATE-')));
        if (!isset($fixtures[$label]) || isset($cases[$label]) || $product->get_status('edit') !== 'draft'
            || (int) $product->get_regular_price('edit') !== 900000 || (int) $product->get_sale_price('edit') !== 700000) {
            throw new RuntimeException('Unexpected imported fixture');
        }
        [$from, $to, $expected_from, $expected_to] = $fixtures[$label];
        $stored_from = $utc($product->get_date_on_sale_from('edit'));
        $stored_to = $utc($product->get_date_on_sale_to('edit'));
        $matches = $stored_from === $expected_from && $stored_to === $expected_to;
        $cases[$label] = compact('from', 'to', 'expected_from', 'expected_to', 'stored_from', 'stored_to', 'matches');
    }
    return [
        'zone' => wp_timezone_string(),
        'imported' => count($cases),
        'matched' => count(array_filter(array_column($cases, 'matches'))),
        'cases' => $cases,
    ];
}
