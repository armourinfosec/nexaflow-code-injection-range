<?php
/**
 * Minimal, dependency-free test harness for the PHP worker.
 *
 * Run inside the image (no network needed):
 *   docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
 *     --user 10001:10001 --tmpfs /srv/worker:uid=10001,gid=10001,mode=0700 --tmpfs /tmp:mode=1777 \
 *     nexaflow-codeinj-range/worker-php:1.0 php tests/run.php
 */
declare(strict_types=1);

require_once dirname(__DIR__) . '/src/bootstrap.php';

use NexaFlow\Worker\UserError;

final class TestFailure extends \RuntimeException
{
}

/** @var array<int, array{0: string, 1: callable}> */
$GLOBALS['nexaflow_tests'] = [];

function test(string $name, callable $body): void
{
    $GLOBALS['nexaflow_tests'][] = [$name, $body];
}

function check(bool $condition, string $message): void
{
    if (!$condition) {
        throw new TestFailure($message);
    }
}

function same(mixed $expected, mixed $actual, string $message = ''): void
{
    if ($expected !== $actual) {
        throw new TestFailure(($message ? "$message: " : '') . 'expected ' . var_export($expected, true) . ', got ' . var_export($actual, true));
    }
}

function contains(string $haystack, string $needle, string $message = ''): void
{
    if (!str_contains($haystack, $needle)) {
        throw new TestFailure(($message ? "$message: " : '') . "missing '$needle' in: " . substr($haystack, 0, 600));
    }
}

function lacks(string $haystack, string $needle, string $message = ''): void
{
    if (str_contains($haystack, $needle)) {
        throw new TestFailure(($message ? "$message: " : '') . "unexpected '$needle' in: " . substr($haystack, 0, 600));
    }
}

/** Run $fn and return the UserError message it throws (fails if it does not throw one). */
function user_error_of(callable $fn): string
{
    try {
        $fn();
    } catch (UserError $e) {
        return $e->getMessage();
    }
    throw new TestFailure('expected a UserError');
}

/** A fresh state directory with a known node token, for in-process lab tests. */
function unit_state(): string
{
    $dir = sys_get_temp_dir() . '/nf-unit-' . bin2hex(random_bytes(4));
    mkdir("$dir/secrets", 0700, true);
    $token = bin2hex(random_bytes(16));
    file_put_contents("$dir/secrets/node-token", $token);
    putenv("WORKER_STATE_DIR=$dir");
    return $token;
}

function token_path(): string
{
    return \NexaFlow\Worker\State::tokenPath();
}

/** A worker started with the built-in PHP server on 127.0.0.1, exactly as in the container. */
final class TestServer
{
    /** @var resource */
    private $process;
    private array $pipes = [];
    public string $stateDir;

    public function __construct(public string $module, public int $port)
    {
        $this->stateDir = sys_get_temp_dir() . "/nf-it-$module";
        @mkdir($this->stateDir, 0700, true);
        $env = [
            'PATH' => '/usr/local/bin:/usr/bin:/bin',
            'HOME' => '/tmp',
            'WORKER_NAME' => 'test-' . strtolower($module),
            'LAB_MODULE' => $module,
            'SERVICE_KEY' => 'test-service-key',
            'WORKER_CONTROL_KEY' => "test-control-key-$module",
            'WORKER_STATE_DIR' => $this->stateDir,
            'PHP_CLI_SERVER_WORKERS' => '3',
        ];
        $this->process = proc_open(
            [PHP_BINARY, '-d', 'memory_limit=96M', '-d', 'display_errors=0', '-S', "127.0.0.1:$port", 'src/server.php'],
            [0 => ['file', '/dev/null', 'r'], 1 => ['file', '/dev/null', 'w'], 2 => ['file', '/dev/null', 'w']],
            $this->pipes,
            NEXAFLOW_WORKER_ROOT,
            $env
        );
        for ($i = 0; $i < 50; $i++) {
            usleep(100000);
            if (@file_get_contents("http://127.0.0.1:$port/healthz") !== false) {
                return;
            }
        }
        throw new TestFailure("server for $module did not start");
    }

    public function controlKey(): string
    {
        return "test-control-key-{$this->module}";
    }

    /** @return array{0: int, 1: array|null, 2: int} status, decoded body, elapsed ms */
    public function request(string $method, string $path, ?array $body = null, array $headers = [], float $timeout = 30): array
    {
        $headerLines = ['Content-Type: application/json'];
        foreach ($headers as $name => $value) {
            $headerLines[] = "$name: $value";
        }
        $context = stream_context_create(['http' => [
            'method' => $method,
            'header' => implode("\r\n", $headerLines),
            'content' => $body === null ? '' : json_encode($body, JSON_PRESERVE_ZERO_FRACTION),
            'ignore_errors' => true,
            'timeout' => $timeout,
        ]]);
        $started = hrtime(true);
        $raw = @file_get_contents("http://127.0.0.1:{$this->port}$path", false, $context);
        $elapsed = (int) ((hrtime(true) - $started) / 1e6);
        $status = 0;
        foreach ($http_response_header ?? [] as $line) {
            if (preg_match('#^HTTP/\S+\s+(\d{3})#', $line, $m)) {
                $status = (int) $m[1];
            }
        }
        return [$status, $raw === false ? null : json_decode($raw, true), $elapsed];
    }

    public function op(string $operation, array $params): array
    {
        return $this->request('POST', "/v1/ops/$operation", ['params' => $params, 'context' => ['actor' => 'test', 'trigger' => 'interactive']], ['X-NexaFlow-Service-Key' => 'test-service-key']);
    }

    public function control(string $method, string $path, ?array $body = null): array
    {
        return $this->request($method, "/v1/control/$path", $body, ['X-Worker-Control-Key' => $this->controlKey()]);
    }

    public function mode(string $mode): void
    {
        [$status, $body] = $this->control('POST', 'mode', ['mode' => $mode]);
        same(200, $status, "switch to $mode");
        same($mode, $body['mode'] ?? null, 'mode after switch');
    }

    public function reset(string $token): void
    {
        [$status, $body] = $this->control('POST', 'reset', ['seed' => ['node_token' => $token, 'values' => []]]);
        same(200, $status, 'reset');
        same(true, $body['seeded'] ?? null, 'seeded after reset');
    }

    public function tokenPath(): string
    {
        return $this->stateDir . '/secrets/node-token';
    }

    public function stop(): void
    {
        $status = proc_get_status($this->process);
        if (!empty($status['pid'])) {
            @posix_kill($status['pid'], 15);
        }
        proc_terminate($this->process, 15);
        proc_close($this->process);
    }
}

/** Processes in the container whose command line contains $needle. */
function processes_matching(string $needle): array
{
    $found = [];
    foreach (glob('/proc/[0-9]*/cmdline') ?: [] as $file) {
        $cmd = str_replace("\0", ' ', (string) @file_get_contents($file));
        if ($cmd !== '' && str_contains($cmd, $needle)) {
            $found[] = trim($cmd);
        }
    }
    return $found;
}

function run_tests(): int
{
    $passed = 0;
    $failed = [];
    foreach ($GLOBALS['nexaflow_tests'] as [$name, $body]) {
        $started = microtime(true);
        try {
            $body();
            $passed++;
            printf("  ok    %-78s %5.0f ms\n", $name, (microtime(true) - $started) * 1000);
        } catch (\Throwable $e) {
            $failed[] = $name;
            printf("  FAIL  %s\n        %s: %s\n", $name, get_class($e), $e->getMessage());
        }
    }
    $total = $passed + count($failed);
    echo "\nworker-php: $passed passed, " . count($failed) . " failed, $total total\n";
    return $failed ? 1 : 0;
}
