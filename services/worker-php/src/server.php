<?php
/**
 * NexaFlow PHP worker: HTTP supervisor (router script for the built-in PHP server, port 8700).
 *
 *   GET  /healthz
 *   POST /v1/ops/<operation>      X-NexaFlow-Service-Key   business operations (NexaFlow web, jobs)
 *   GET  /v1/control/status       X-Worker-Control-Key     this worker's key only
 *   POST /v1/control/reset        X-Worker-Control-Key     {"seed": {"node_token", "values"}}
 *   POST /v1/control/mode         X-Worker-Control-Key     {"mode": "vulnerable" | "secure"}
 *   GET  /v1/control/info         X-Worker-Control-Key     isolation self-report
 *
 * Nothing supplied by a caller is evaluated in this process: every operation runs in a
 * short-lived executor process (Executor::run).
 */
declare(strict_types=1);

require __DIR__ . '/bootstrap.php';

use NexaFlow\Worker\Config;
use NexaFlow\Worker\Executor;
use NexaFlow\Worker\Info;
use NexaFlow\Worker\State;

header_remove('X-Powered-By');

function respond(int $status, array $body): bool
{
    $reasons = [200 => 'OK', 400 => 'Bad Request', 401 => 'Unauthorized', 404 => 'Not Found',
        422 => 'Unprocessable Content', 500 => 'Internal Server Error', 504 => 'Gateway Timeout'];
    header(sprintf('HTTP/1.1 %d %s', $status, $reasons[$status] ?? 'Error'), true, $status);
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    echo json_encode($body, JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE | JSON_PARTIAL_OUTPUT_ON_ERROR | JSON_PRESERVE_ZERO_FRACTION);
    return true;
}

function json_body(): ?array
{
    $raw = file_get_contents('php://input');
    if ($raw === false || strlen($raw) > 2 * 1024 * 1024) {
        return null;
    }
    $data = json_decode($raw, true);
    return is_array($data) ? $data : null;
}

function header_value(string $name): ?string
{
    $key = 'HTTP_' . strtoupper(str_replace('-', '_', $name));
    return isset($_SERVER[$key]) ? (string) $_SERVER[$key] : null;
}

try {
    $method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
    $path = (string) parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH);
    $labClass = Config::labClass();
    $labId = $labClass::LAB_ID;

    if ($method === 'GET' && $path === '/healthz') {
        return respond(200, ['ok' => true, 'worker' => Config::workerName(), 'lab_id' => $labId]);
    }

    if ($method === 'POST' && preg_match('#^/v1/ops/([A-Za-z0-9_.-]+)$#', $path, $m)) {
        if (!Config::secretMatches('SERVICE_KEY', header_value('X-NexaFlow-Service-Key'))) {
            return respond(401, ['ok' => false, 'error' => 'Unauthorized.']);
        }
        $operation = $m[1];
        if (!isset($labClass::OPERATIONS[$operation])) {
            return respond(404, ['ok' => false, 'error' => 'Unknown operation.']);
        }
        $body = json_body();
        if ($body === null) {
            return respond(400, ['ok' => false, 'error' => 'The request could not be processed.']);
        }
        $params = is_array($body['params'] ?? null) ? $body['params'] : [];
        $state = State::load();
        $mode = $state['mode'];
        $budget = (float) $labClass::OPERATIONS[$operation][2];

        $outcome = Executor::run((string) Config::env('LAB_MODULE'), $operation, $mode, $params, $budget);
        State::update(static function (array $s) use ($outcome): array {
            $s['operations'] = (int) ($s['operations'] ?? 0) + 1;
            if ($outcome['kind'] === 'timeout' || $outcome['kind'] === 'crash') {
                $s['executor_restarts'] = (int) ($s['executor_restarts'] ?? 0) + 1;
            }
            return $s;
        });

        $elapsed = $outcome['elapsed_ms'];
        return match ($outcome['kind']) {
            'ok' => respond(200, ['ok' => true, 'mode' => $mode, 'result' => $outcome['result'], 'elapsed_ms' => $elapsed]),
            'timeout' => respond(504, ['ok' => false, 'mode' => $mode, 'error' => 'The request took too long to process.', 'timeout' => true, 'elapsed_ms' => $elapsed]),
            'error' => $outcome['status'] === 422
                ? respond(422, ['ok' => false, 'mode' => $mode, 'error' => $outcome['error'], 'elapsed_ms' => $elapsed])
                : respond(500, ['ok' => false, 'mode' => $mode, 'error' => 'The service could not complete the request.', 'elapsed_ms' => $elapsed]),
            default => respond(500, ['ok' => false, 'mode' => $mode, 'error' => 'The service could not complete the request.', 'elapsed_ms' => $elapsed]),
        };
    }

    if (str_starts_with($path, '/v1/control/')) {
        if (!Config::secretMatches('WORKER_CONTROL_KEY', header_value('X-Worker-Control-Key'))) {
            return respond(401, ['ok' => false, 'error' => 'Unauthorized.']);
        }
        if ($method === 'GET' && $path === '/v1/control/status') {
            return respond(200, State::status(State::load(), $labId));
        }
        if ($method === 'POST' && $path === '/v1/control/reset') {
            $body = json_body() ?? [];
            $seed = is_array($body['seed'] ?? null) ? $body['seed'] : [];
            $token = (string) ($seed['node_token'] ?? '');
            $values = $seed['values'] ?? [];
            if (!preg_match('/^[0-9a-f]{32}$/', $token) || !is_array($values)) {
                return respond(400, ['ok' => false, 'error' => 'A seed with a 32-character hex node_token is required.']);
            }
            return respond(200, State::status(State::reset($token, $values), $labId));
        }
        if ($method === 'POST' && $path === '/v1/control/mode') {
            $mode = (string) ((json_body() ?? [])['mode'] ?? '');
            if (!in_array($mode, State::MODES, true)) {
                return respond(400, ['ok' => false, 'error' => "Mode must be 'vulnerable' or 'secure'."]);
            }
            // Executors are per request, so the next evaluation already starts fresh in the new mode.
            $state = State::update(static function (array $s) use ($mode): array {
                $s['mode'] = $mode;
                return $s;
            });
            return respond(200, State::status($state, $labId));
        }
        if ($method === 'GET' && $path === '/v1/control/info') {
            return respond(200, Info::collect());
        }
    }

    return respond(404, ['ok' => false, 'error' => 'Not found.']);
} catch (\Throwable $e) {
    error_log('[server] ' . get_class($e) . ': ' . $e->getMessage());
    return respond(500, ['ok' => false, 'error' => 'The service could not complete the request.']);
}
