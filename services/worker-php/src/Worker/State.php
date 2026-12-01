<?php
declare(strict_types=1);

namespace NexaFlow\Worker;

/**
 * Worker state on the tmpfs workspace (WORKER_STATE_DIR, default /srv/worker):
 *
 *   state/state.json      mode, seeded, seed values, counters
 *   secrets/node-token    32 hex characters, mode 0400
 *
 * The built-in PHP server runs several worker processes, so every change is made
 * under an exclusive lock.
 */
final class State
{
    public const MODES = ['vulnerable', 'secure'];

    public static function dir(): string
    {
        $dir = getenv('WORKER_STATE_DIR');
        return rtrim($dir !== false && $dir !== '' ? $dir : '/srv/worker', '/');
    }

    public static function tokenPath(): string
    {
        return self::dir() . '/secrets/node-token';
    }

    private static function statePath(): string
    {
        return self::dir() . '/state/state.json';
    }

    /** @return resource */
    private static function lock(int $operation)
    {
        $lockFile = sys_get_temp_dir() . '/.nexaflow-worker-' . md5(self::dir()) . '.lock';
        $handle = fopen($lockFile, 'c');
        if ($handle === false) {
            throw new \RuntimeException('cannot open the state lock');
        }
        flock($handle, $operation);
        return $handle;
    }

    /** @param resource $handle */
    private static function unlock($handle): void
    {
        flock($handle, LOCK_UN);
        fclose($handle);
    }

    public static function load(): array
    {
        $handle = self::lock(LOCK_EX);
        try {
            $state = self::read();
            if ($state === null) {
                $state = self::fresh('vulnerable', bin2hex(random_bytes(16)), [], false);
            }
            return $state;
        } finally {
            self::unlock($handle);
        }
    }

    /** Apply $change to the state under the lock and return the new state. */
    public static function update(callable $change): array
    {
        $handle = self::lock(LOCK_EX);
        try {
            $state = self::read() ?? self::fresh('vulnerable', bin2hex(random_bytes(16)), [], false);
            $state = $change($state);
            self::write($state);
            return $state;
        } finally {
            self::unlock($handle);
        }
    }

    public static function reset(string $nodeToken, array $values): array
    {
        $handle = self::lock(LOCK_EX);
        try {
            $mode = (self::read() ?? [])['mode'] ?? 'vulnerable';
            $restarts = (self::read() ?? [])['executor_restarts'] ?? 0;
            self::wipe(self::dir());
            $state = self::fresh($mode, $nodeToken, $values, true);
            $state['executor_restarts'] = $restarts;
            self::write($state);
            return $state;
        } finally {
            self::unlock($handle);
        }
    }

    private static function fresh(string $mode, string $nodeToken, array $values, bool $seeded): array
    {
        $dir = self::dir();
        foreach (['state', 'secrets'] as $sub) {
            if (!is_dir("$dir/$sub")) {
                mkdir("$dir/$sub", 0700, true);
            }
        }
        $token = self::tokenPath();
        if (is_file($token)) {
            @chmod($token, 0600);
            @unlink($token);
        }
        file_put_contents($token, $nodeToken);
        chmod($token, 0400);
        $state = [
            'mode' => in_array($mode, self::MODES, true) ? $mode : 'vulnerable',
            'seeded' => $seeded,
            'values' => $values,
            'operations' => 0,
            'executor_restarts' => 0,
            'last_reset_at' => gmdate('Y-m-d\TH:i:s\Z'),
        ];
        self::write($state);
        return $state;
    }

    private static function read(): ?array
    {
        $path = self::statePath();
        if (!is_file($path) || !is_file(self::tokenPath())) {
            return null;
        }
        $data = json_decode((string) file_get_contents($path), true);
        return is_array($data) ? $data : null;
    }

    private static function write(array $state): void
    {
        $path = self::statePath();
        if (!is_dir(dirname($path))) {
            mkdir(dirname($path), 0700, true);
        }
        $tmp = $path . '.tmp';
        file_put_contents($tmp, json_encode($state, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES));
        rename($tmp, $path);
    }

    /** Remove everything inside $dir (the tmpfs mount point itself stays). */
    private static function wipe(string $dir): void
    {
        if (!is_dir($dir)) {
            mkdir($dir, 0700, true);
            return;
        }
        foreach (scandir($dir) ?: [] as $entry) {
            if ($entry === '.' || $entry === '..') {
                continue;
            }
            $path = "$dir/$entry";
            if (is_dir($path) && !is_link($path)) {
                @chmod($path, 0700);
                self::wipe($path);
                @rmdir($path);
            } else {
                @unlink($path);
            }
        }
    }

    public static function status(array $state, string $labId): array
    {
        return [
            'lab_id' => $labId,
            'worker' => Config::workerName(),
            'mode' => $state['mode'],
            'seeded' => (bool) $state['seeded'],
            'last_reset_at' => $state['last_reset_at'],
            'operations' => (int) $state['operations'],
            'executor' => ['restarts' => (int) ($state['executor_restarts'] ?? 0)],
        ];
    }
}
