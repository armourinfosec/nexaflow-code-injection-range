<?php
/**
 * NexaFlow PHP worker: shared bootstrap for the HTTP supervisor and the executor.
 */
declare(strict_types=1);

ini_set('display_errors', '0');
ini_set('log_errors', '1');
ini_set('error_log', 'php://stderr');
error_reporting(E_ALL & ~E_DEPRECATED & ~E_USER_DEPRECATED);

define('NEXAFLOW_WORKER_ROOT', dirname(__DIR__));

$vendorAutoload = NEXAFLOW_WORKER_ROOT . '/vendor/autoload.php';
if (is_file($vendorAutoload)) {
    require $vendorAutoload;
}

// NexaFlow\Worker\Labs\X → src/Labs/X.php, NexaFlow\Worker\X → src/Worker/X.php
spl_autoload_register(static function (string $class): void {
    $map = ['NexaFlow\\Worker\\Labs\\' => __DIR__ . '/Labs/', 'NexaFlow\\Worker\\' => __DIR__ . '/Worker/'];
    foreach ($map as $prefix => $dir) {
        if (strncmp($class, $prefix, strlen($prefix)) === 0) {
            $file = $dir . str_replace('\\', '/', substr($class, strlen($prefix))) . '.php';
            if (is_file($file)) {
                require $file;
            }
            return;
        }
    }
});
