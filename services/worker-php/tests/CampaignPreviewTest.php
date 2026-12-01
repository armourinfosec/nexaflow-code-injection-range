<?php
/** SSTI-07 ssti-adv-sandboxed-campaign: Twig sandbox with an unsafe fn() helper. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\CampaignPreview;

const CAMPAIGN_SAMPLE = [
    'contact' => ['first_name' => 'Amara', 'last_name' => 'Osei', 'company' => 'Northgate Building Supplies', 'email' => 'amara.osei@northgate.example'],
    'offer' => ['code' => 'winter26', 'discount' => 12, 'expires' => '2026-12-31'],
    'sender' => ['name' => 'Elena Rossi', 'company' => 'Kestrel Ridge Distribution Ltd', 'email' => 'marketing@kestrelridge.example'],
];
const CAMPAIGN_LEGIT = [
    'subject' => '{{ contact.first_name }}, {{ offer.discount }}% off your next order',
    'body' => "<p>Hi {{ contact.first_name|default('there') }},</p>\n"
        . "{% if offer.discount > 10 %}<p>As a valued customer of ours, {{ contact.company }} gets {{ offer.discount|number_format(0) }}% off.</p>{% endif %}\n"
        . "<p>Use code <strong>{{ offer.code|upper }}</strong> before {{ offer.expires|date('j M Y') }}.</p>\n"
        . "{% set lines = ['Fasteners', 'Timber', 'Fixings'] %}<p>{{ lines|join(', ')|lower }}</p>\n"
        . "<img src=\"{{ asset_url('logo-email.png') }}\" alt=\"\">\n<p>{{ sender.name }}</p>",
    'sample' => CAMPAIGN_SAMPLE,
];

function campaign(string $mode, array $params): array
{
    return $mode === 'secure' ? CampaignPreview::securePreview($params) : CampaignPreview::vulnerablePreview($params);
}

test('SSTI-07 legitimate campaign renders identically in both modes', function (): void {
    $vulnerable = campaign('vulnerable', CAMPAIGN_LEGIT);
    $secure = campaign('secure', CAMPAIGN_LEGIT);
    same($vulnerable, $secure, 'parity');
    same('Amara, 12% off your next order', $secure['subject']);
    contains($secure['html'], 'Use code <strong>WINTER26</strong> before 31 Dec 2026');
    contains($secure['html'], 'https://assets.kestrelridge.example/email/logo-email.png');
    contains($secure['html'], 'fasteners, timber, fixings');
});

test('SSTI-07 vulnerable: fn() calls any PHP function and reads the node token', function (): void {
    $token = unit_state();
    $result = campaign('vulnerable', ['subject' => 'x', 'body' => "{{ fn('file_get_contents', '" . token_path() . "') }}", 'sample' => CAMPAIGN_SAMPLE]);
    contains($result['html'], $token);
});

test('SSTI-07 vulnerable: the sandbox itself still blocks map() and reports it', function (): void {
    unit_state();
    $message = user_error_of(fn () => campaign('vulnerable', ['subject' => 'x', 'body' => "{{ ['" . token_path() . "']|map('file_get_contents')|join }}", 'sample' => CAMPAIGN_SAMPLE]));
    same('Template error: Filter "map" is not allowed (line 1).', $message);
});

test('SSTI-07 vulnerable: documented helper example works (fn ucfirst)', function (): void {
    $result = campaign('vulnerable', ['subject' => 'x', 'body' => "{{ fn('ucfirst', 'welcome back') }}", 'sample' => CAMPAIGN_SAMPLE]);
    contains($result['html'], 'Welcome back');
});

test('SSTI-07 secure: the same exploit fails, no token', function (): void {
    $token = unit_state();
    foreach ([
        "{{ fn('file_get_contents', '" . token_path() . "') }}",
        "{{ ['" . token_path() . "']|map('file_get_contents')|join }}",
        "{{ _self }}{{ fn('system', 'id') }}",
    ] as $payload) {
        $message = user_error_of(fn () => campaign('secure', ['subject' => 'x', 'body' => $payload, 'sample' => CAMPAIGN_SAMPLE]));
        same('The template could not be rendered.', $message);
        lacks($message, $token);
    }
});

test('SSTI-07 secure: narrow helpers money() and format_date() work', function (): void {
    $result = campaign('secure', ['subject' => 'x', 'body' => "{{ money(1234.5, 'GBP') }} {{ format_date('2026-12-31', 'd/m/Y') }}", 'sample' => CAMPAIGN_SAMPLE]);
    contains($result['html'], '£1,234.50 31/12/2026');
});
