<?php

// Offline CLI experiment only. All HTML comes from the synthetic Python generator.
declare(strict_types=1);

use App\Dto\VariantFilterDto;
use App\Dto\VariantStrategyDto;
use App\Enums\StockStatus;
use App\Services\SchemaOrgService;
use App\Services\VariantExtractor;
use App\Services\VariantMatcher;

if (PHP_SAPI !== 'cli' || $argc !== 1) {
    exit(2);
}
require __DIR__ . '/../artifacts/bridge-lab/pricebuddy-1.1.7/vendor/autoload.php';

function priceOf(mixed $price): ?int {
    if ($price === null) {
        return null;
    }
    if (!is_numeric($price) || (string)(int)$price !== (string)$price) {
        throw new RuntimeException('Expected a whole KRW price');
    }
    return (int)$price;
}

$dom = VariantStrategyDto::fromArray([
    'type' => 'dom',
    'value' => 'section.variant',
    'options' => ['.size'],
    'out_of_stock' => '.blocked',
    'price' => '.amount',
    'id' => '.sku',
]);
$rules = [
    'id' => VariantFilterDto::fromArray(['id' => 'A']),
    'label' => VariantFilterDto::fromArray(['values' => ['Large']]),
    'both' => VariantFilterDto::fromArray(['values' => ['Large'], 'id' => 'A']),
];
function resolved($variants, VariantFilterDto $filter): ?array {
    if ($variants === null) {
        return null;
    }
    $result = VariantMatcher::resolve($variants, $filter, 'ko_KR', 'KRW');
    return [
        $result['status']->value,
        priceOf($result['price']),
        $result['matched']->pluck('id')->all(),
    ];
}

$rows = [];
$paired = [];
while (($line = fgets(STDIN)) !== false) {
    [$pages, $variantsOfPage] = json_decode($line, true, 16, JSON_THROW_ON_ERROR);
    $row = [];
    $micro = $pages['micro'];
    $row['first'] = [
        StockStatus::fromSchemaOrgAvailability(SchemaOrgService::parseMicrodata($micro, 'availability'))->value,
        priceOf(SchemaOrgService::parseMicrodata($micro, 'price')),
        [SchemaOrgService::parseMicrodata($micro, 'title')],
    ];
    $pages['dom'] = $pages['html'];
    foreach ($pages as $format => $body) {
        $variants = VariantExtractor::extract($body, $format === 'dom' ? $dom : null);
        foreach ($format === 'group' ? array_keys($rules) : ['id'] as $filter) {
            $key = $filter === 'id' ? $format : $filter;
            $row[$key] = resolved($variants, $rules[$filter]);
        }
    }
    $rows[] = $row;
    $pair = [];
    foreach ($variantsOfPage as $change => $body) {
        $pair[$change] = [
            'dom' => resolved(VariantExtractor::extract($body, $dom), $rules['id']),
            'group' => resolved(VariantExtractor::extract($body), $rules['id']),
        ];
    }
    $paired[] = $pair;
}
echo json_encode([
    'php' => PHP_VERSION,
    'laravel' => Composer\InstalledVersions::getPrettyVersion('laravel/framework'),
    'crawler' => Composer\InstalledVersions::getPrettyVersion('symfony/dom-crawler'),
    'observations' => $rows,
    'paired' => $paired,
], JSON_THROW_ON_ERROR);
