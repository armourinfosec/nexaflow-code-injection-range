<?php
/** GQL-02 api-gql-template-fragment: EmailTemplate.preview compiles the template's subject and body as Twig. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\GqlSnippet;

const GQL_SNIPPET_SAMPLE = [
    'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods & Co', 'email' => 'jordan.ellis@harbourline.example'],
    'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
    'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
];
const GQL_SNIPPET_LEGIT = "Hi {customer.first_name},\n\nInvoice {invoice.number} for {invoice.total} {invoice.currency} is due on {invoice.due_date}.";
const GQL_SNIPPET_SUBJECT = 'Invoice {invoice.number} from {sender.company}';
const GQL_SNIPPET_EXPLOIT = '{{ 4817*2903 }}';
const GQL_SNIPPET_PRODUCT = '13983751';

function gql_snippet(string $mode, string $body, string $subject = GQL_SNIPPET_SUBJECT, ?array $sample = GQL_SNIPPET_SAMPLE): array
{
    $params = ['subject' => $subject, 'body' => $body, 'sample' => $sample];
    return $mode === 'secure' ? GqlSnippet::securePreview($params) : GqlSnippet::vulnerablePreview($params);
}

test('GQL-02 legitimate merge tags render identically in both modes', function (): void {
    $vulnerable = gql_snippet('vulnerable', GQL_SNIPPET_LEGIT);
    $secure = gql_snippet('secure', GQL_SNIPPET_LEGIT);
    same($vulnerable, $secure, 'parity');
    same('Invoice INV-2026-0142 from Kestrel Ridge Distribution Ltd', $secure['subject']);
    contains($secure['html'], "<p>Hi Jordan,</p>\n<p>Invoice INV-2026-0142 for 4,860.00 GBP is due on 2026-12-15.</p>");
    contains($secure['html'], 'Harbourline Foods &amp; Co', 'values are HTML-encoded');
    same(gql_snippet('vulnerable', GQL_SNIPPET_LEGIT, sample: null), gql_snippet('secure', GQL_SNIPPET_LEGIT, sample: null), 'parity with the default customer');
    contains(gql_snippet('secure', GQL_SNIPPET_LEGIT, sample: null)['html'], '<p>Hi Jordan,</p>');
});

test('GQL-02 vulnerable: the template is compiled and computes the designated product', function (): void {
    $result = gql_snippet('vulnerable', GQL_SNIPPET_EXPLOIT);
    contains($result['html'], GQL_SNIPPET_PRODUCT);
    lacks($result['html'], '{{');
    $a = random_int(1000, 9999);
    $b = random_int(1000, 9999);
    contains(gql_snippet('vulnerable', "Ref {{{$a}*{$b}}}")['html'], (string) ($a * $b));
    same('49', gql_snippet('vulnerable', 'x', "{{ 7*'7' }}")['subject']);
});

test('GQL-02 vulnerable: Twig errors surface with the engine message', function (): void {
    $message = user_error_of(fn () => gql_snippet('vulnerable', 'Total {{ 7*7 }'));
    contains($message, 'Template error: ');
    contains($message, '(line 1)');
});

test('GQL-02 vulnerable: the template reaches PHP callables (map file_get_contents reads the node token)', function (): void {
    $token = unit_state();
    $result = gql_snippet('vulnerable', "{{ ['" . token_path() . "']|map('file_get_contents')|join }}");
    contains($result['html'], $token);
});

test('GQL-02 secure: the same payloads stay literal text in the subject and body', function (): void {
    $token = unit_state();
    $payloads = [GQL_SNIPPET_EXPLOIT, "{{7*7}} {{7*'7'}}", "{{ ['" . token_path() . "']|map('file_get_contents')|join }}", 'Total {{ 7*7 }'];
    foreach ($payloads as $payload) {
        $result = gql_snippet('secure', $payload, $payload);
        lacks($result['html'], GQL_SNIPPET_PRODUCT);
        lacks($result['html'], $token);
        lacks($result['subject'], $token);
        contains($result['html'], '{{', 'payload shown as written');
        contains($result['subject'], '{{', 'subject shown as written');
    }
    contains(gql_snippet('secure', GQL_SNIPPET_EXPLOIT)['html'], '<p>' . GQL_SNIPPET_EXPLOIT . '</p>');
    same(GQL_SNIPPET_EXPLOIT, gql_snippet('secure', 'x', GQL_SNIPPET_EXPLOIT)['subject']);
});

test('GQL-02 input checks: empty body, length and value types', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        same('Enter a message body.', user_error_of(fn () => gql_snippet($mode, "  \n")));
        same('The template is too long.', user_error_of(fn () => gql_snippet($mode, GQL_SNIPPET_LEGIT, str_repeat('a', 501))));
        same('The template is too long.', user_error_of(fn () => gql_snippet($mode, str_repeat('a', 20001))));
        same('The request contains an invalid value.', user_error_of(fn () => [GqlSnippet::class, $mode . 'Preview'](['subject' => 'Hi', 'body' => ['x']])));
    }
});
