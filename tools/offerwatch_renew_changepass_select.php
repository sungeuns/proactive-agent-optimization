<?php
declare(strict_types=1);

// Companion for publisher.php. The authoritative origin supplies a fresh,
// independently complete observation for a single, serialised publication.
namespace OfferWatch\ChangePass;

function selectReply(array $prior, array $actual, string $scope, array $skus, int $seq, int $at,
    bool $covered, bool $allowPatch = true): array {
    $aligned = $prior['rows'] === $actual;
    $state = advance($prior,$scope,$skus,$seq,$at,$actual,$covered && $aligned);
    $head = $state['head'];
    $all = ['head'=>$head,'kind'=>'board','rows'=>$actual];
    if (!$allowPatch || !$state['signal']['complete']) return [$state,$all];
    $patch = ['head'=>$head,'kind'=>'patch'] + patchRows($state);
    $size = static fn(array $a): int =>
        strlen(gzencode(json_encode($a, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES),6));
    return [$state,$size($patch)<$size($all)?$patch:$all];
}
