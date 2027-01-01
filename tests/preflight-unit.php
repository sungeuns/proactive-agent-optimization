<?php
/**
 * Standalone PHP 8.2+ on a 64-bit machine. Run from the project root.
 * php -n tests/preflight-unit.php
 * LD_LIBRARY_PATH=artifacts/woo/runtime/usr/lib/x86_64-linux-gnu artifacts/woo/runtime/usr/bin/php8.5 -n tests/preflight-unit.php
 */
declare(strict_types=1);

use function OfferWatch\Preflight\{below, decimal, instant, parse_plan, warnings};

if (PHP_SAPI !== 'cli' || defined('ABSPATH') || realpath($_SERVER['SCRIPT_FILENAME']) !== __FILE__) {
    exit(1);
}

// WordPress is absent. The only calls needed here are hook registration and error localization.
define('ABSPATH', __DIR__ . '/');
function add_action(string $hook, callable $callback, int $priority): void {}
function determine_locale(): string { return 'en_US'; }
require dirname(__DIR__) . '/woocommerce/offerwatch/offerwatch.php';

// Throw even with zend.assertions disabled.
$checks = 0;
function same(mixed $actual, mixed $expected, string $case): void {
    global $checks;
    if ($actual !== $expected) {
        throw new RuntimeException($case . ' expected ' . var_export($expected, true)
            . ', got ' . var_export($actual, true));
    }
    ++$checks;
}

function reject(string $plan, string $reason): void {
    try {
        parse_plan($plan);
    } catch (InvalidArgumentException $error) {
        same(str_starts_with($error->getMessage(), $reason), true, 'Validation reason ' . $reason);
        return;
    }
    throw new RuntimeException('Accepted an invalid plan expecting ' . $reason);
}

// A store's local clock must have no effect on already normalized UTC instants.
date_default_timezone_set('Asia/Kolkata');
same(instant('2000-01-01T00:00:00Z'), 946684800, 'first allowed second');
same(instant('2099-12-31T23:59:59Z'), 4102444799, 'last allowed second');
foreach ([2000, 2001, 2024, 2038, 2099] as $year) {
    foreach ([31, $year % 4 === 0 ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31] as $index => $days) {
        $month = sprintf('%04d-%02d-', $year, $index + 1);
        $last = $month . $days . 'T23:59:59Z';
        same(gmdate('Y-m-d\TH:i:s\Z', instant($last)), $last, 'month end ' . $month);
        same(instant($month . ($days + 1) . 'T00:00:00Z'), null, 'invalid rollover ' . $month);
    }
}
foreach (['1999-12-31T23:59:59Z', '2100-01-01T00:00:00Z', '2026-13-01T00:00:00Z',
          '2026-01-00T00:00:00Z', '2026-01-01T24:00:00Z', '2026-01-01T00:60:00Z',
          '2026-01-01T00:00:60Z', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00Z',
          '2026-01-01T00:00:00.0Z', '2026-01-01 00:00:00Z', "2026-01-01T00:00:00Z\n", ''] as $bad) {
    same(instant($bad), null, 'invalid UTC ' . $bad);
}

$header = "SKU,Date sale price starts,Date sale price ends\n";
$start = '2000-01-01T00:00:00Z';
$end = '2000-01-01T00:00:01Z';
$times = ",$start,$end";
$one = $header . 'A.b_1-2' . $times;
foreach ([$one, $one . "\n", "\xEF\xBB\xBF" . str_replace("\n", "\r\n", $one . "\n")] as $plan) {
    same(parse_plan($plan), [['A.b_1-2', 946684800, 946684801]], 'one second sale');
}
$batch = $header;
$expected = [];
foreach (range(0, 99) as $i) {
    $sku = str_pad((string) $i, 64, '_');
    $batch .= $sku . $times . "\n";
    $expected[] = [$sku, 946684800, 946684801];
}
same(parse_plan($batch), $expected, '100 maximum-length SKUs in order');
reject($batch . 'EXTRA' . $times, 'Use the exact header');
reject($header, 'Use the exact header');
reject(strtolower($one), 'Use the exact header');
reject(str_repeat('x', 16384), 'Use the exact header');
reject(str_repeat('x', 16385), 'The file exceeds');
foreach (['', 'A.b_1-2' . $times, 'a.B_1-2' . $times, 'B,' . $start, "B,$start,", "B,,$end",
          "B,$start,$start", "B,$end,$start", 'B' . $times . ',100'] as $line) {
    reject($one . "\n" . $line . "\n", 'Line 3.');
}
foreach (['', ' A', 'A ', '-1', '_2', '=3', '"ABC"', 'A/B', '곰', "A\0B", str_repeat('A', 65)] as $sku) {
    reject($header . $sku . $times, 'Line 2.');
}

// Exact decimal ordering against integer ten-thousandths, including adjacent values above 2^53.
$amounts = [0, 1, 9, 10, 11, 100, 900, 1000, 1100, 9999, 10000, 10001, 19999, 20000,
            99999, 100000, 9007199254740992, 9007199254740993];
function amount(int $units): string {
    return sprintf('%d.%04d', intdiv($units, 10000), $units % 10000);
}
foreach ($amounts as $left) {
    $normalized = decimal(amount($left));
    same(decimal('00' . amount($left) . '00'), $normalized, 'padding ' . $left);
    foreach ($amounts as $right) {
        same(below($normalized, decimal(amount($right))), $left < $right, "$left below $right");
    }
}
same(below(decimal('9007199254740992'), decimal('9007199254740993')), true, 'large integer price');
foreach ([null, false, 0, '', '1.', '.5', '+2', '-1', '1e3', '1,000', "5\n"] as $bad) {
    same(decimal($bad), null, 'invalid price');
}

// Only saved product fields are available. Any read outside edit context fails the test.
final class SavedProduct {
    public function __construct(private array $fields = []) {
        $this->fields += [
            'status' => 'publish', 'stock_status' => 'instock', 'manage_stock' => false,
            'stock_quantity' => null, 'backorders' => 'no', 'regular_price' => '10',
            'sale_price' => '7.5', 'price' => '007.50',
        ];
    }
    public function __call(string $name, array $arguments): mixed {
        $field = substr($name, 4);
        if (!str_starts_with($name, 'get_') || $arguments !== ['edit'] || !array_key_exists($field, $this->fields)) {
            throw new RuntimeException('Unexpected product access ' . $name);
        }
        return $this->fields[$field];
    }
}

$drift = new SavedProduct(['price' => '10']);
foreach ([99 => [], 100 => ['current'], 101 => ['current'], 102 => ['current'], 103 => []] as $now => $flags) {
    same(warnings($drift, 100, 102, $now), $flags, 'inclusive window ' . $now);
}
foreach ([[null, null], [null, 102], [100, null], [101, 101], [102, 100]] as [$first, $last]) {
    same(warnings($drift, $first, $last, 101), [], 'no bounded window');
}
foreach ([
    [[], []],
    [['sale_price' => '0', 'price' => '0.00'], []],
    [['sale_price' => ''], ['sale']],
    [['regular_price' => ''], ['sale']],
    [['sale_price' => '10.0'], ['sale']],
    [['sale_price' => '10.001'], ['sale']],
    [['price' => ''], ['current']],
    [['stock_quantity' => 0, 'backorders' => 'yes'], []],
    [['stock_status' => 'outofstock'], ['stock']],
    [['manage_stock' => true, 'stock_quantity' => null], ['stock']],
    [['manage_stock' => true, 'stock_quantity' => 0], ['stock']],
    [['manage_stock' => true, 'stock_quantity' => 1, 'backorders' => 'notify'], ['backorders']],
    [['status' => 'draft', 'manage_stock' => true, 'stock_quantity' => -1,
      'backorders' => 'yes', 'sale_price' => ''], ['unpublished', 'stock', 'backorders', 'sale']],
] as $case => [$fields, $flags]) {
    same(warnings(new SavedProduct($fields), 100, 102, 101), $flags, 'saved fields ' . $case);
}
echo "OfferWatch preflight unit checks passed ($checks assertions)\n";
