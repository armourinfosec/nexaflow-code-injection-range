<?php
/**
 * Executor: evaluates exactly one request in this short-lived process, then exits.
 *
 * Input (stdin):  {"module", "operation", "mode", "params"}
 * Output (stdout): {"ok": true, "result": ...} or {"ok": false, "status": 422|500, "error": "..."}
 *
 * Started by Executor::run() with its own process group, a memory limit and a wall-clock
 * budget enforced by the supervisor.
 */
declare(strict_types=1);

ob_start();
require __DIR__ . '/bootstrap.php';

use NexaFlow\Worker\Dispatcher;
use NexaFlow\Worker\UserError;

$GLOBALS['nexaflow_done'] = false;

$emit = static function (array $message): void {
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    fwrite(STDOUT, json_encode(
        $message,
        JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE | JSON_PARTIAL_OUTPUT_ON_ERROR | JSON_PRESERVE_ZERO_FRACTION
    ));
};

register_shutdown_function(static function () use ($emit): void {
    if ($GLOBALS['nexaflow_done']) {
        return;
    }
    $error = error_get_last();
    if ($error !== null) {
        fwrite(STDERR, 'fatal: ' . $error['message'] . "\n");
    }
    $emit(['ok' => false, 'status' => 500, 'error' => 'The service could not complete the request.']);
});

$input = json_decode((string) stream_get_contents(STDIN), true);
if (!is_array($input)) {
    $GLOBALS['nexaflow_done'] = true;
    $emit(['ok' => false, 'status' => 500, 'error' => 'The service could not complete the request.']);
    exit(0);
}

try {
    $result = Dispatcher::run(
        (string) ($input['module'] ?? ''),
        (string) ($input['operation'] ?? ''),
        ($input['mode'] ?? '') === 'secure' ? 'secure' : 'vulnerable',
        is_array($input['params'] ?? null) ? $input['params'] : []
    );
    $message = ['ok' => true, 'result' => $result];
} catch (UserError $e) {
    $message = ['ok' => false, 'status' => 422, 'error' => $e->getMessage()];
} catch (\Throwable $e) {
    fwrite(STDERR, get_class($e) . ': ' . $e->getMessage() . "\n");
    $message = ['ok' => false, 'status' => 500, 'error' => 'The service could not complete the request.'];
}

$GLOBALS['nexaflow_done'] = true;
$emit($message);
exit(0);
