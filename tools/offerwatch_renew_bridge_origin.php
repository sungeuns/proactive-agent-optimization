<?php
// Local trial only. The caller checks shop, SKU, area, price, currency and stock.
declare(strict_types=1);

namespace OfferWatch\Bridge;

const MAX_MS = 253402300799999; // Last millisecond of year 9999 UTC.

function quote(array $row): array {
    if (!array_is_list($row) || count($row) !== 4 ||
        !is_int($row[0]) || $row[0] < 1 || $row[0] > 999999999 ||
        !is_int($row[1]) || $row[1] < 1 || $row[1] > MAX_MS ||
        !is_int($row[2]) || $row[2] < 1 || $row[2] > 999999999 || $row[3] !== 1) {
        throw new \InvalidArgumentException('Invalid public price');
    }
    return array_combine(['revision', 'applied_ms', 'total_krw', 'in_stock'], $row);
}

function utc(int $tick): string {
    return gmdate('Y-m-d H:i:s', intdiv($tick, 1000)) . sprintf('.%03d UTC', $tick % 1000);
}

function paragraph(string $label, array $row): string {
    return "<p>$label $row[0]차 · 적용 " . utc($row[1]) . " · 배송 포함 $row[2]원 · 재고 있음</p>";
}

function render(array $current, ?array $prior, int $end, string $fmt): string {
    $now = quote($current);
    $before = $prior === null ? null : quote($prior);
    if ($end <= $current[1] || $end > MAX_MS ||
        ($prior !== null && ($prior[0] !== $current[0] - 1 || $prior[1] >= $current[1]))) {
        throw new \InvalidArgumentException('Invalid public history or deadline');
    }
    return match ($fmt) {
        'html' => '<!doctype html><html lang="ko"><meta charset="utf-8"><title>Demo RP-01</title>'
            . '<h1>Demo RP-01 · 배송지 63122</h1>'
            . paragraph('현재', $current)
            . ($prior === null ? '' : paragraph('직전', $prior))
            . '<p>마감 ' . utc($end) . '</p></html>',
        'json' => json_encode([
            'shop' => 'Demo', 'sku' => 'RP-01', 'zone' => '63122',
            'current' => $now, 'prior' => $before, 'until_ms' => $end,
        ], JSON_THROW_ON_ERROR),
        default => throw new \InvalidArgumentException('Invalid public format'),
    };
}
