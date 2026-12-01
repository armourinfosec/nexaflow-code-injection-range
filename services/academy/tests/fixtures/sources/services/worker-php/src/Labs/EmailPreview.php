<?php
// @region vulnerable
function vulnerable_preview(array $params): array {
    $source = preg_replace('/\{([a-z_.]+)\}/', '{{ $1 }}', $params['body']);
    return ['html' => $twig->createTemplate($source)->render($ctx)];   // sink
}
// @endregion
// @region secure
function secure_preview(array $params): array {
    return ['html' => MergeTags::render($params['body'], $ctx)];
}
// @endregion
