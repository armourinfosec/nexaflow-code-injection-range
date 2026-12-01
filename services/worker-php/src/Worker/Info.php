<?php
declare(strict_types=1);

namespace NexaFlow\Worker;

/** Isolation self-report for GET /v1/control/info, read from /proc and /sys/fs/cgroup. */
final class Info
{
    public static function collect(): array
    {
        $status = self::procStatus();
        return [
            'worker' => Config::workerName(),
            'runtime' => 'PHP ' . PHP_VERSION,
            'uid' => function_exists('posix_getuid') ? posix_getuid() : (int) self::firstField($status['Uid'] ?? ''),
            'gid' => function_exists('posix_getgid') ? posix_getgid() : (int) self::firstField($status['Gid'] ?? ''),
            'read_only_root' => self::rootIsReadOnly(),
            'cap_eff' => $status['CapEff'] ?? null,
            'no_new_privs' => ($status['NoNewPrivs'] ?? '0') === '1',
            'seccomp' => $status['Seccomp'] ?? null,
            'pids_max' => self::readTrim('/sys/fs/cgroup/pids.max'),
            'memory_max' => self::readTrim('/sys/fs/cgroup/memory.max'),
            'cpu_max' => self::readTrim('/sys/fs/cgroup/cpu.max'),
            'docker_socket' => file_exists('/var/run/docker.sock') || file_exists('/run/docker.sock'),
            'internet_reachable' => self::tcp('1.1.1.1', 443),
            'metadata_reachable' => self::tcp('169.254.169.254', 80),
            'host_reachable' => self::hostReachable(),
            'external_dns' => self::externalDns(),
        ];
    }

    private static function procStatus(): array
    {
        $fields = [];
        foreach (@file('/proc/self/status', FILE_IGNORE_NEW_LINES) ?: [] as $line) {
            [$key, $value] = array_pad(explode(':', $line, 2), 2, '');
            $fields[trim($key)] = trim($value);
        }
        return $fields;
    }

    private static function firstField(string $value): string
    {
        return preg_split('/\s+/', trim($value))[0] ?? '';
    }

    private static function readTrim(string $path): ?string
    {
        $value = @file_get_contents($path);
        return $value === false ? null : trim($value);
    }

    private static function rootIsReadOnly(): bool
    {
        $probe = '/.nexaflow-write-probe';
        if (@file_put_contents($probe, 'x') === false) {
            return true;
        }
        @unlink($probe);
        return false;
    }

    private static function tcp(string $host, int $port, float $timeout = 1.5): bool
    {
        $errno = 0;
        $errstr = '';
        $socket = @fsockopen($host, $port, $errno, $errstr, $timeout);
        if ($socket === false) {
            return false;
        }
        fclose($socket);
        return true;
    }

    private static function hostReachable(): bool
    {
        $ip = gethostbyname((string) gethostname());
        if (!filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) || str_starts_with($ip, '127.')) {
            return false;
        }
        $parts = explode('.', $ip);
        $gateway = "{$parts[0]}.{$parts[1]}.{$parts[2]}.1";
        foreach ([22, 80, 8580, 8590] as $port) {
            if (self::tcp($gateway, $port, 1.0)) {
                return true;
            }
        }
        return false;
    }

    private static function externalDns(): bool
    {
        $addresses = @gethostbynamel('example.com');
        return is_array($addresses) && $addresses !== [];
    }
}
