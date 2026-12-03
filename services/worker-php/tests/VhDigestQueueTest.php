<?php
/** SOAP-VH-03 api-soap-vh-digest-timing: the digest is rendered before it is queued; only the time tells. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\VhDigestQueue;
use NexaFlow\Worker\State;

const DIGEST_PASSWORD = 'm4tq8zke';
const DIGEST_ALPHABET = '0123456789abcdefghijklmnopqrstuvwxyz';
const DIGEST_SAMPLE = [
    'approvals' => [
        ['number' => 'PR-2026-0042', 'amount' => '12,400.00', 'currency' => 'GBP', 'department' => 'Operations', 'cost_center' => 'OPS-210', 'vendor' => 'Halden Racking', 'description' => 'Pallet racking', 'requester' => 'Priya Raman'],
        ['number' => 'PR-2026-0043', 'amount' => '860.00', 'currency' => 'GBP', 'department' => 'Finance', 'cost_center' => 'FIN-100', 'vendor' => 'Penrose Office', 'description' => 'Chairs', 'requester' => 'Marcus Lindqvist'],
    ],
    'approver' => ['full_name' => 'Priya Raman', 'email' => 'priya.raman@kestrelridge.example'],
    'workflow' => ['name' => 'Purchase approval'],
];
const DIGEST_LEGIT = '{{ approvals|length }} purchase requests are waiting for {{ approver.full_name }}.';

/** The timing probe: slow when the relay password's character at $index is >= $char. No '[', no blocked words. */
function digest_probe(int $index, string $char): string
{
    return "{% if attribute(attribute(tenant,'mail_'~'relay'),'pass'~'word')|slice($index,1) >= '$char' %}"
        . '{% for a in 1..40000 %}{% for b in 1..1000 %}{% endfor %}{% endfor %}{% endif %}';
}

function digest_seed(): void
{
    unit_state();
    State::reset(bin2hex(random_bytes(16)), ['relay_password' => DIGEST_PASSWORD]);
}

/** @return array{0: array, 1: int} result, elapsed ms */
function digest_queue(string $mode, string $body, string $subject = 'Approvals digest'): array
{
    $params = ['subject' => $subject, 'body' => $body, 'sample' => DIGEST_SAMPLE];
    $started = hrtime(true);
    $result = $mode === 'secure' ? VhDigestQueue::secureQueue($params) : VhDigestQueue::vulnerableQueue($params);
    return [$result, (int) ((hrtime(true) - $started) / 1e6)];
}

function digest_queued(array $result, string $message): void
{
    same(true, $result['queued'] ?? null, $message);
    check((bool) preg_match('/^dg_[0-9a-f]{8}$/', (string) ($result['digest'] ?? '')), "$message: digest id");
    same(['queued', 'digest'], array_keys($result), "$message: nothing but the queueing");
}

test('SOAP-VH-03 both builds queue every digest: legitimate, broken or unknown variables', function (): void {
    digest_seed();
    foreach (['vulnerable', 'secure'] as $mode) {
        foreach ([DIGEST_LEGIT, '{% if %}', '{{ nothing.here }}', '{{ 1/0 }}', '{{ approvals|length * 2 }}', 'Plain text'] as $body) {
            [$result] = digest_queue($mode, $body);
            digest_queued($result, "$mode: $body");
        }
    }
    contains(user_error_of(fn () => digest_queue('vulnerable', '   ')), 'Enter the digest body');
    contains(user_error_of(fn () => digest_queue('secure', str_repeat('x', 301))), 'too long');
    same(DIGEST_PASSWORD, VhDigestQueue::relayPassword(), 'seeded relay password');
});

test('SOAP-VH-03 the timing probe passes the TemplateService v2 firewall rules', function (): void {
    foreach ([[0, '0'], [7, 'z']] as [$index, $char]) {
        $probe = digest_probe($index, $char);
        check(mb_strlen($probe) <= 300, 'at most 300 characters');
        lacks($probe, '[');
        check(stripos($probe, 'password') === false && stripos($probe, 'mail_relay') === false, 'no blocked words');
    }
});

test('SOAP-VH-03 vulnerable: a true condition makes the digest slow, a binary search reads the password', function (): void {
    digest_seed();
    [$result, $slow] = digest_queue('vulnerable', digest_probe(0, 'a'));      // 'm' >= 'a'
    digest_queued($result, 'true probe');
    [$result, $fast] = digest_queue('vulnerable', digest_probe(0, 'n'));      // 'm' >= 'n' is false
    digest_queued($result, 'false probe');
    check($slow >= 300 && $slow >= 3 * $fast, "true $slow ms against false $fast ms");
    $threshold = ($slow + $fast) / 2;
    $password = '';
    foreach ([0, 1] as $index) {
        [$low, $high] = [0, strlen(DIGEST_ALPHABET) - 1];          // the largest character c with password[i] >= c
        while ($low < $high) {
            $mid = intdiv($low + $high + 1, 2);
            [, $ms] = digest_queue('vulnerable', digest_probe($index, DIGEST_ALPHABET[$mid]));
            if ($ms >= $threshold) {
                $low = $mid;
            } else {
                $high = $mid - 1;
            }
        }
        $password .= DIGEST_ALPHABET[$low];
    }
    same(substr(DIGEST_PASSWORD, 0, 2), $password, 'first two characters');
});

test('SOAP-VH-03 secure: nothing is compiled, the probe is fast and the relay is no merge field', function (): void {
    digest_seed();
    [$result, $ms] = digest_queue('secure', digest_probe(0, 'a'));
    digest_queued($result, 'secure probe');
    check($ms < 300, "secure probe took $ms ms");
    [, $loop] = digest_queue('secure', '{% for a in 1..40000 %}{% for b in 1..1000 %}{% endfor %}{% endfor %}');
    check($loop < 300, "secure loop took $loop ms");
    $fields = VhDigestQueue::mergeFields(['approvals' => DIGEST_SAMPLE['approvals'], 'approver' => DIGEST_SAMPLE['approver'], 'workflow' => DIGEST_SAMPLE['workflow']]);
    $json = json_encode($fields);
    lacks($json, 'mail_relay');
    lacks($json, DIGEST_PASSWORD);
    same('2 purchase requests are waiting for Priya Raman.', VhDigestQueue::merge(DIGEST_LEGIT, $fields));
    same('Relay:  KESTREL RIDGE DISTRIBUTION', VhDigestQueue::merge('Relay: {{ tenant.mail_relay.password }} {{ tenant.name|upper }}', $fields));
    same('{% if 1 %}x{% endif %} &lt;b&gt;', VhDigestQueue::merge('{% if 1 %}x{% endif %} <b>', $fields));
});

test('SOAP-VH-03 over HTTP: the executor answers queued at once or after the loop, never more', function (): void {
    $s = new TestServer('VhDigestQueue', 8741);
    try {
        [$status] = $s->control('POST', 'reset', ['seed' => ['node_token' => bin2hex(random_bytes(16)), 'values' => ['relay_password' => DIGEST_PASSWORD]]]);
        same(200, $status, 'reset with the relay password');
        $times = [];
        foreach (['vulnerable', 'secure'] as $mode) {
            $s->mode($mode);
            foreach (['true' => digest_probe(0, 'm'), 'false' => digest_probe(0, 'n')] as $kind => $body) {
                [$status, $body, $ms] = $s->op('digest.queue', ['subject' => 'Approvals digest', 'body' => $body, 'sample' => DIGEST_SAMPLE]);
                same(200, $status, "$mode $kind");
                same($mode, $body['mode'] ?? null, "$mode $kind mode");
                digest_queued($body['result'] ?? [], "$mode $kind");
                $times["$mode $kind"] = $ms;
            }
        }
        check($times['vulnerable true'] >= 300 && $times['vulnerable true'] >= 3 * $times['vulnerable false'], json_encode($times));
        check($times['secure true'] < $times['vulnerable true'] / 2, json_encode($times));
    } finally {
        $s->stop();
    }
});
