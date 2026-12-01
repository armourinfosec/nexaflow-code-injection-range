<?php
declare(strict_types=1);

namespace NexaFlow\Worker;

/**
 * Runs one evaluation in a fresh PHP CLI process (src/executor.php).
 *
 * The child gets its own session and process group (setsid), a 64 MB memory limit, a
 * minimal environment without the worker's keys, and a wall-clock budget. When the budget
 * runs out the whole process group is killed and the caller answers 504.
 */
final class Executor
{
    private const MAX_OUTPUT = 4 * 1024 * 1024;

    /**
     * @return array{kind: string, status?: int, result?: mixed, error?: string, elapsed_ms: int}
     *         kind = ok | error | timeout | crash
     */
    public static function run(string $module, string $operation, string $mode, array $params, float $budget): array
    {
        $started = hrtime(true);
        $command = [
            'setsid', PHP_BINARY,
            '-d', 'memory_limit=64M',
            '-d', 'max_execution_time=' . ((int) ceil($budget) + 2),
            '-d', 'display_errors=0',
            '-d', 'log_errors=1',
            '-d', 'error_log=/dev/stderr',
            '-d', 'expose_php=0',
            NEXAFLOW_WORKER_ROOT . '/src/executor.php',
        ];
        $env = [
            'PATH' => '/usr/local/bin:/usr/bin:/bin',
            'HOME' => '/tmp',
            'TMPDIR' => '/tmp',
            'LANG' => 'C.UTF-8',
            'WORKER_STATE_DIR' => State::dir(),
        ];
        $pipes = [];
        $process = proc_open($command, [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, '/tmp', $env);
        if (!is_resource($process)) {
            return ['kind' => 'crash', 'elapsed_ms' => self::elapsed($started)];
        }
        $pid = (int) (proc_get_status($process)['pid'] ?? 0);

        fwrite($pipes[0], json_encode([
            'module' => $module,
            'operation' => $operation,
            'mode' => $mode,
            'params' => $params,
        ], JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE | JSON_PRESERVE_ZERO_FRACTION));
        fclose($pipes[0]);

        stream_set_blocking($pipes[1], false);
        stream_set_blocking($pipes[2], false);
        $stdout = '';
        $stderr = '';
        $open = [1 => $pipes[1], 2 => $pipes[2]];
        $deadline = $started + (int) ($budget * 1e9);
        $timedOut = false;

        while ($open) {
            $remaining = $deadline - hrtime(true);
            if ($remaining <= 0) {
                $timedOut = true;
                break;
            }
            $read = array_values($open);
            $write = $except = null;
            $ready = @stream_select($read, $write, $except, 0, (int) min(200000, max(1000, $remaining / 1000)));
            if ($ready === false) {
                break;
            }
            foreach ($open as $fd => $stream) {
                $chunk = fread($stream, 65536);
                if ($chunk !== false && $chunk !== '') {
                    if ($fd === 1 && strlen($stdout) < self::MAX_OUTPUT) {
                        $stdout .= $chunk;
                    } elseif ($fd === 2 && strlen($stderr) < 65536) {
                        $stderr .= $chunk;
                    }
                }
                if (feof($stream)) {
                    fclose($stream);
                    unset($open[$fd]);
                }
            }
        }

        if ($timedOut) {
            self::killGroup($pid, $process);
            foreach ($open as $stream) {
                fclose($stream);
            }
            proc_close($process);
            return ['kind' => 'timeout', 'elapsed_ms' => self::elapsed($started)];
        }

        foreach ($open as $stream) {
            fclose($stream);
        }
        // Reap the child; anything it started in its own group goes with it.
        self::killGroup($pid, $process);
        proc_close($process);
        if ($stderr !== '') {
            error_log('[executor] ' . trim(substr($stderr, 0, 2000)));
        }

        $message = json_decode($stdout, true);
        if (!is_array($message) || !array_key_exists('ok', $message)) {
            return ['kind' => 'crash', 'elapsed_ms' => self::elapsed($started)];
        }
        if ($message['ok'] === true) {
            return ['kind' => 'ok', 'result' => $message['result'] ?? null, 'elapsed_ms' => self::elapsed($started)];
        }
        return [
            'kind' => 'error',
            'status' => (int) ($message['status'] ?? 500),
            'error' => (string) ($message['error'] ?? 'The service could not complete the request.'),
            'elapsed_ms' => self::elapsed($started),
        ];
    }

    /** @param resource $process */
    private static function killGroup(int $pid, $process): void
    {
        if ($pid > 1 && function_exists('posix_kill')) {
            @posix_kill(-$pid, 9);
        }
        @proc_terminate($process, 9);
    }

    private static function elapsed(int $started): int
    {
        return (int) round((hrtime(true) - $started) / 1e6);
    }
}
