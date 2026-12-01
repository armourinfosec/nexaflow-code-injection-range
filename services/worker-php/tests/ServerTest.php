<?php
/**
 * The worker over HTTP, as NexaFlow and the validator use it: authentication, control API,
 * modes, resets, executor limits and process clean-up. One built-in PHP server per lab.
 */
declare(strict_types=1);

$GLOBALS['servers'] = [];

function server(string $module): TestServer
{
    static $ports = ['EmailPreview' => 8711, 'CampaignPreview' => 8712, 'ReportFormula' => 8713];
    return $GLOBALS['servers'][$module] ??= new TestServer($module, $ports[$module]);
}

const SERVER_EXPLOITS = [
    // module => [operation, params builder (token path) → params, how the exploit shows in the result]
    'EmailPreview' => 'email.preview',
    'CampaignPreview' => 'campaign.preview',
    'ReportFormula' => 'report.compute',
];

function exploit_params(string $module, string $tokenPath): array
{
    return match ($module) {
        'EmailPreview' => ['subject' => 'x', 'body' => "{{ ['$tokenPath']|map('file_get_contents')|join }}"],
        'CampaignPreview' => ['subject' => 'x', 'body' => "{{ fn('file_get_contents', '$tokenPath') }}"],
        'ReportFormula' => ['rows' => [['amount' => 1.0]], 'columns' => [['label' => 'Check', 'formula' => "file_get_contents('$tokenPath')"]]],
    };
}

function legit_params(string $module): array
{
    return match ($module) {
        'EmailPreview' => ['subject' => 'Invoice {invoice.number}', 'body' => 'Hi {customer.first_name}'],
        'CampaignPreview' => ['subject' => 'Hello', 'body' => '<p>Hi {{ contact.first_name }}</p>'],
        'ReportFormula' => ['rows' => [['amount' => 100.0]], 'columns' => [['label' => 'Gross', 'formula' => '{amount} * 1.2']]],
    };
}

foreach (array_keys(SERVER_EXPLOITS) as $module) {
    $operation = SERVER_EXPLOITS[$module];

    test("$module: /healthz names the worker and its lab", function () use ($module): void {
        [$status, $body] = server($module)->request('GET', '/healthz');
        same(200, $status);
        same(true, $body['ok']);
        check(str_starts_with((string) $body['lab_id'], 'ssti-') || str_starts_with((string) $body['lab_id'], 'ci-'), 'lab id');
    });

    test("$module: ops need the service key; unknown routes are 404", function () use ($module, $operation): void {
        $s = server($module);
        same(401, $s->request('POST', "/v1/ops/$operation", ['params' => []])[0], 'no key');
        same(401, $s->request('POST', "/v1/ops/$operation", ['params' => []], ['X-NexaFlow-Service-Key' => 'wrong'])[0], 'wrong key');
        same(404, $s->request('POST', '/v1/ops/no.such.op', ['params' => []], ['X-NexaFlow-Service-Key' => 'test-service-key'])[0], 'unknown op');
        same(404, $s->request('GET', '/admin')[0], 'unknown path');
    });

    test("$module: control API accepts only this worker's control key", function () use ($module): void {
        $s = server($module);
        same(401, $s->request('GET', '/v1/control/status')[0], 'no key');
        same(401, $s->request('GET', '/v1/control/status', null, ['X-Worker-Control-Key' => 'test-service-key'])[0], 'service key');
        same(401, $s->request('GET', '/v1/control/status', null, ['X-Worker-Control-Key' => 'test-control-key-Other'])[0], 'other worker key');
        [$status, $body] = $s->control('GET', 'status');
        same(200, $status);
        same('vulnerable', $body['mode']);
        same(false, $body['seeded'], 'not seeded before the validator resets it');
        same(400, $s->control('POST', 'reset', ['seed' => ['node_token' => 'not-hex']])[0], 'bad seed');
        same(400, $s->control('POST', 'mode', ['mode' => 'debug'])[0], 'bad mode');
    });

    test("$module: legitimate request works in both modes", function () use ($module, $operation): void {
        $s = server($module);
        $s->mode('vulnerable');
        [$status, $body] = $s->op($operation, legit_params($module));
        same(200, $status);
        same('vulnerable', $body['mode']);
        $s->mode('secure');
        [$status2, $body2] = $s->op($operation, legit_params($module));
        same(200, $status2);
        same('secure', $body2['mode']);
        same($body['result'], $body2['result'], 'parity over HTTP');
        $s->mode('vulnerable');
    });

    test("$module: exploit returns the seeded node token when vulnerable, not when secure", function () use ($module, $operation): void {
        $s = server($module);
        $token = bin2hex(random_bytes(16));
        $s->mode('vulnerable');
        $s->reset($token);
        same($token, trim((string) file_get_contents($s->tokenPath())), 'token written');
        same('0400', substr(sprintf('%o', fileperms($s->tokenPath())), -4), 'token mode');
        [$status, $body] = $s->op($operation, exploit_params($module, $s->tokenPath()));
        same(200, $status, 'vulnerable status');
        contains(json_encode($body), $token, 'vulnerable leaks the token');

        $s->mode('secure');
        [$status, $body] = $s->op($operation, exploit_params($module, $s->tokenPath()));
        check(in_array($status, [200, 422], true), "secure answers normally (got $status)");
        lacks(json_encode($body), $token, 'secure keeps the token');
        same('secure', $body['mode']);

        // A reset keeps the mode and rotates the token.
        $next = bin2hex(random_bytes(16));
        $s->reset($next);
        same('secure', $s->control('GET', 'status')[1]['mode'], 'mode survives reset');
        $s->mode('vulnerable');
        [, $body] = $s->op($operation, exploit_params($module, $s->tokenPath()));
        contains(json_encode($body), $next, 'new token after reset');
        lacks(json_encode($body), $token, 'old token gone');
    });

    test("$module: info reports the container's confinement", function () use ($module): void {
        [$status, $info] = server($module)->control('GET', 'info');
        same(200, $status);
        foreach (['worker', 'runtime', 'uid', 'gid', 'read_only_root', 'cap_eff', 'no_new_privs', 'seccomp', 'pids_max', 'memory_max', 'cpu_max', 'docker_socket', 'internet_reachable', 'metadata_reachable', 'host_reachable', 'external_dns'] as $key) {
            check(array_key_exists($key, $info), "info.$key present");
        }
        same(false, $info['docker_socket'], 'no Docker socket');
        same(false, $info['internet_reachable'], 'no internet');
        same(false, $info['metadata_reachable'], 'no metadata');
        if (posix_getuid() === 10001) {
            same(10001, $info['uid']);
        }
    });
}

test('EmailPreview: designated product over HTTP, literal when secure', function (): void {
    $s = server('EmailPreview');
    $s->mode('vulnerable');
    [$a, $b] = [random_int(1000, 9999), random_int(1000, 9999)];
    [$status, $body] = $s->op('email.preview', ['subject' => 'x', 'body' => "{{{$a}*{$b}}}"]);
    same(200, $status);
    contains($body['result']['html'], (string) ($a * $b));
    $s->mode('secure');
    [, $body] = $s->op('email.preview', ['subject' => 'x', 'body' => "{{{$a}*{$b}}}"]);
    lacks($body['result']['html'], (string) ($a * $b));
    $s->mode('vulnerable');
});

test('EmailPreview: a template loop is killed at the 5 s budget (504), the worker recovers', function (): void {
    $s = server('EmailPreview');
    $before = $s->control('GET', 'status')[1]['executor']['restarts'];
    [$status, $body, $elapsed] = $s->op('email.preview', ['subject' => 'x', 'body' => '{% for a in 1..20000 %}{% for b in 1..20000 %}{% endfor %}{% endfor %}']);
    same(504, $status);
    same(true, $body['timeout'] ?? null);
    check($elapsed >= 4900 && $elapsed < 7500, "killed near 5 s (took $elapsed ms)");
    same(200, $s->request('GET', '/healthz')[0], 'healthy after timeout');
    same(200, $s->op('email.preview', legit_params('EmailPreview'))[0], 'works after timeout');
    same($before + 1, $s->control('GET', 'status')[1]['executor']['restarts'], 'restart counted');
});

test('ReportFormula: an infinite loop is killed at the 3 s budget and leaves no process', function (): void {
    $s = server('ReportFormula');
    $s->mode('vulnerable');
    [$status, , $elapsed] = $s->op('report.compute', ['rows' => [['amount' => 1.0]], 'columns' => [['label' => 'Loop', 'formula' => '(function () { while (true) {} })()']]]);
    same(504, $status);
    check($elapsed >= 2900 && $elapsed < 5000, "killed near 3 s (took $elapsed ms)");
    usleep(200000);
    same([], processes_matching('src/executor.php'), 'executor process gone');
    same(200, $s->op('report.compute', legit_params('ReportFormula'))[0], 'works after timeout');
});

test('ReportFormula: background processes started by a formula are killed with the executor', function (): void {
    $s = server('ReportFormula');
    [$status] = $s->op('report.compute', ['rows' => [['amount' => 1.0]], 'columns' => [['label' => 'Bg', 'formula' => "exec('sleep 37 > /dev/null 2>&1 &')"]]]);
    same(200, $status);
    usleep(300000);
    same([], processes_matching('sleep 37'), 'no lingering process');
});

test('ReportFormula: the executor does not inherit the worker keys', function (): void {
    $s = server('ReportFormula');
    [, $body] = $s->op('report.compute', ['rows' => [['amount' => 1.0]], 'columns' => [
        ['label' => 'Service', 'formula' => "getenv('SERVICE_KEY')"],
        ['label' => 'Control', 'formula' => "getenv('WORKER_CONTROL_KEY')"],
    ]]);
    same([[false, false]], $body['result']['values']);
});

test('Memory exhaustion fails the request (500) and the worker stays healthy', function (): void {
    $s = server('ReportFormula');
    [$status] = $s->op('report.compute', ['rows' => [['amount' => 1.0]], 'columns' => [['label' => 'Big', 'formula' => "strlen(str_repeat('x', 200000000))"]]]);
    same(500, $status);
    $c = server('CampaignPreview');
    $c->mode('vulnerable');
    [$status2] = $c->op('campaign.preview', ['subject' => 'x', 'body' => "{{ fn('str_repeat', 'x', 200000000) }}"]);
    same(500, $status2);
    same(200, $s->request('GET', '/healthz')[0]);
    same(200, $c->op('campaign.preview', legit_params('CampaignPreview'))[0]);
});

test('Output is capped at 64 KB per value', function (): void {
    $s = server('ReportFormula');
    [, $body] = $s->op('report.compute', ['rows' => [['amount' => 1.0]], 'columns' => [['label' => 'Long', 'formula' => "str_repeat('a', 100000)"]]]);
    same(65536, strlen($body['result']['values'][0][0]));
});

register_shutdown_function(static function (): void {
    foreach ($GLOBALS['servers'] as $server) {
        $server->stop();
    }
});
