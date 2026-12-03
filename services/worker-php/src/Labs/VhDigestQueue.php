<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\State;
use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Loader\ArrayLoader;

/**
 * TemplateService v2 → QueueDigest (api-soap-vh-digest-timing).
 *
 * The approvals digest is the daily e-mail that lists the purchase requests waiting for an approver. An
 * integration sends the digest's subject and body (workflow notification syntax, for example
 * {{ approvals|length }} requests are waiting); the digest is rendered for the approver at once, so that a broken
 * template never reaches the mailer, and queued for the next send window. The answer only confirms the queueing:
 * a digest that cannot be rendered is dropped quietly, the same way the mailer drops undeliverable mail.
 *
 * The tenant's outbound mail relay is part of the tenant record the mailer works with.
 */
final class VhDigestQueue
{
    public const LAB_ID = 'api-soap-vh-digest-timing';

    public const OPERATIONS = [
        'digest.queue' => ['vulnerableQueue', 'secureQueue', 6],
    ];

    private const MAX_TEXT = 300;
    private const MAX_APPROVALS = 20;
    private const APPROVAL = ['number' => '', 'amount' => '0.00', 'currency' => 'GBP', 'department' => '', 'cost_center' => '',
        'vendor' => '', 'description' => '', 'requester' => ''];
    private const SAMPLE = [
        'approver' => ['full_name' => 'Approver', 'email' => ''],
        'workflow' => ['name' => 'Purchase approval'],
    ];
    private const TENANT = ['name' => 'Kestrel Ridge Distribution', 'support_email' => 'support@kestrelridge.example'];
    private const RELAY = ['host' => 'smtp-relay.kestrelridge.example', 'port' => 587, 'username' => 'nexaflow-digest'];

    /** The relay password of this reset (seeded by the range; derived when the worker was never seeded). */
    public static function relayPassword(): string
    {
        $values = State::load()['values'] ?? [];
        $password = is_array($values) ? ($values['relay_password'] ?? null) : null;
        return is_string($password) && $password !== '' ? $password : Chain::derive('relay-password', 8);
    }

    // @region vulnerable
    public static function vulnerableQueue(array $params): array
    {
        [$subject, $body, $context] = self::inputs($params);
        $context['tenant'] = self::TENANT + ['mail_relay' => self::RELAY + ['password' => self::relayPassword()]];
        $twig = new Environment(new ArrayLoader(), ['autoescape' => 'html', 'cache' => false, 'strict_variables' => false]);
        try {
            // Rendered now, before queueing: the integration only learns that the digest was accepted.
            $twig->createTemplate($subject, 'digest_subject')->render($context);   // SINK
            $twig->createTemplate($body, 'digest_body')->render($context);         // SINK
        } catch (\Throwable) {
            // dropped quietly, like undeliverable mail
        }
        return self::queued();
    }
    // @endregion

    // @region secure
    public static function secureQueue(array $params): array
    {
        [$subject, $body, $context] = self::inputs($params);
        // Digests are data-only: {{ name }} merge fields of the documented variables (with an optional upper,
        // lower, title or length filter) are replaced by value; anything else is text. Nothing is compiled, and
        // the tenant's mail settings are the mailer's business, never a template's.
        $fields = self::mergeFields($context);
        self::merge($subject, $fields);
        self::merge($body, $fields);
        return self::queued();
    }

    /** The values a data-only digest can show. @return array<string, string|int> */
    public static function mergeFields(array $context): array
    {
        return [
            'approvals' => count($context['approvals']),
            'approver.full_name' => (string) $context['approver']['full_name'],
            'approver.email' => (string) $context['approver']['email'],
            'workflow.name' => (string) $context['workflow']['name'],
            'tenant.name' => self::TENANT['name'],
            'tenant.support_email' => self::TENANT['support_email'],
        ];
    }

    public static function merge(string $text, array $fields): string
    {
        $parts = preg_split('/(\{\{\s*[a-z_]+(?:\.[a-z_]+)*\s*(?:\|\s*[a-z_]+\s*)?\}\})/', $text, -1, PREG_SPLIT_DELIM_CAPTURE) ?: [];
        $out = '';
        foreach ($parts as $i => $part) {
            if ($i % 2 === 0) {
                $out .= htmlspecialchars($part, ENT_QUOTES | ENT_SUBSTITUTE | ENT_HTML5, 'UTF-8');
                continue;
            }
            preg_match('/^\{\{\s*([a-z_.]+)\s*(?:\|\s*([a-z_]+)\s*)?\}\}$/', $part, $m);
            $value = $fields[$m[1]] ?? '';
            $value = match ($m[2] ?? '') {
                'upper' => mb_strtoupper((string) $value),
                'lower' => mb_strtolower((string) $value),
                'title' => mb_convert_case((string) $value, MB_CASE_TITLE),
                'length' => is_int($value) ? $value : mb_strlen((string) $value),
                default => $value,
            };
            $out .= htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE | ENT_HTML5, 'UTF-8');
        }
        return $out;
    }
    // @endregion

    /** @return array{0: string, 1: string, 2: array} */
    private static function inputs(array $params): array
    {
        $subject = Support::text($params, 'subject', self::MAX_TEXT);
        $body = Support::text($params, 'body', self::MAX_TEXT);
        if (trim($body) === '') {
            throw new UserError('Enter the digest body.');
        }
        $sample = is_array($params['sample'] ?? null) ? $params['sample'] : [];
        $context = Support::sample($sample, self::SAMPLE);
        $approvals = [];
        foreach (array_slice(is_array($sample['approvals'] ?? null) ? array_values($sample['approvals']) : [], 0, self::MAX_APPROVALS) as $row) {
            $approvals[] = Support::sample(['row' => $row], ['row' => self::APPROVAL])['row'];
        }
        $context['approvals'] = $approvals;
        return [$subject, $body, $context];
    }

    private static function queued(): array
    {
        return ['queued' => true, 'digest' => 'dg_' . bin2hex(random_bytes(4))];
    }
}
