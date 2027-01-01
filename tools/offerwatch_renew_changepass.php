<?php
declare(strict_types=1);

// Local functions for one fixed, ordered public cohort. No network, hooks or storage.
namespace OfferWatch\ChangePass;

function requireValue(bool $ok): void {
    if (!$ok) throw new \InvalidArgumentException('Incomplete public quote group');
}

function labels(array $keys): void {
    requireValue(array_is_list($keys) && count($keys) >= 1 && count($keys) <= 64);
    $seen = [];
    foreach ($keys as $key) {
        requireValue(is_string($key) && preg_match('/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/D', $key) === 1);
        requireValue(!isset($seen[strtolower($key)]));
        $seen[strtolower($key)] = true;
    }
}

function validate(array $skus, array $rows): void {
    labels($skus);
    requireValue(array_is_list($rows) && count($rows) === count($skus));
    foreach ($rows as $item) {
        requireValue(is_array($item) && array_is_list($item) && count($item) === 5);
        foreach ($item as $n) requireValue(is_int($n) && $n >= 0 && $n <= 1000000000);
        requireValue($item[0] > 0);
    }
}

// Single unit, public KRW, one shipping bracket. The caller must supply all
// applicable public charges and isolate versions of every eligibility rule.
function observe(array $ids, int $shipping, array $fees): array {
    requireValue(function_exists('wc_get_product') && !wc_tax_enabled() && get_woocommerce_currency() === 'KRW');
    labels(array_keys($ids));
    requireValue(array_keys($ids) === array_keys($fees));
    $values = [];
    foreach ($ids as $sku => $id) {
        $p = wc_get_product($id);
        requireValue($p && $p->is_type('simple') && $p->get_sku() === $sku
            && $p->managing_stock() && !$p->backorders_allowed() && !$p->is_virtual()
            && !$p->is_taxable() && $p->get_status() === 'publish' && $p->is_purchasable());
        $price = (string)$p->get_price();
        requireValue(preg_match('/^[1-9][0-9]{0,8}$/D', $price) === 1);
        $qty = $p->is_in_stock() ? $p->get_stock_quantity() : 0;
        $held = wc_get_held_stock_quantity($p);
        requireValue(is_numeric($qty) && is_numeric($held)
            && (float)$qty === (float)(int)$qty && (float)$held === (float)(int)$held);
        $values[] = [(int)$price, $shipping, $fees[$sku], (int)$qty, (int)$held];
    }
    validate(array_keys($ids), $values);
    return $values;
}

function start(string $scope, array $skus, int $seq, int $at, int $until, array $rows): array {
    labels([$scope]);
    validate($skus, $rows);
    requireValue($seq > 0 && $seq <= 253402300799999 && $at > 0 && $at < $until && $until <= 253402300799999);
    $base = compact('scope', 'skus', 'seq', 'at', 'until');
    $head = compact('scope', 'seq', 'at');
    $bits = str_repeat('0', intdiv(count($skus) + 3, 4));
    $signal = ['scope'=>$scope, 'from'=>$seq, 'to'=>$seq, 'through'=>$at, 'bits'=>$bits, 'complete'=>true];
    return compact('base', 'head', 'signal', 'rows');
}

function marked(string $bits, int $index): bool {
    return (hexdec($bits[strlen($bits)-1-intdiv($index,4)]) & (1 << ($index%4))) !== 0;
}

function advance(array $state, string $scope, array $skus, int $seq, int $at, array $rows, bool $covered): array {
    validate($skus, $rows);
    requireValue(array_keys($state) === ['base','head','signal','rows']);
    $base = $state['base'];
    $prev = $state['head'];
    $mask = $state['signal'];
    $bits = $mask['bits'];
    validate($skus, $state['rows']);
    requireValue($scope === $base['scope'] && $scope === $prev['scope'] && $scope === $mask['scope']
        && $skus === $base['skus'] && $seq > $prev['seq'] && $seq <= 253402300799999
        && $at > $prev['at'] && $at < $base['until'] && $mask['from'] === $base['seq']
        && $mask['to'] === $prev['seq'] && $mask['through'] === $prev['at']
        && is_bool($mask['complete']) && is_string($bits)
        && strlen($bits) === intdiv(count($skus)+3,4) && preg_match('/^[0-9a-f]+$/D', $bits) === 1);
    foreach ($rows as $i => $value) {
        if ($value === $state['rows'][$i]) continue;
        $j = strlen($bits) - 1 - intdiv($i, 4);
        $bits[$j] = dechex(hexdec($bits[$j]) | (1 << ($i%4)));
    }
    $head = compact('scope', 'seq', 'at');
    $signal = ['scope'=>$scope, 'from'=>$base['seq'], 'to'=>$seq, 'through'=>$at,
        'bits'=>$bits, 'complete'=>$covered && $mask['complete'] && $seq === $prev['seq'] + 1];
    return compact('base','head','signal','rows');
}

function patchRows(array $state): array {
    $signal = $state['signal'];
    $changes = [];
    foreach ($state['rows'] as $i => $row) {
        if (marked($signal['bits'], $i)) $changes[] = [$i, $row];
    }
    return compact('signal','changes');
}
