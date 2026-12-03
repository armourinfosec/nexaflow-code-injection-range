<?php
/**
 * Regression tests for the PHP worker: every lab's legitimate behaviour (both modes), its
 * exploit on the vulnerable implementation, the same exploit failing on the secure one, the
 * HTTP contract, and the executor's limits.
 *
 *   php tests/run.php
 */
declare(strict_types=1);

require __DIR__ . '/lib.php';
require __DIR__ . '/EmailPreviewTest.php';
require __DIR__ . '/CampaignPreviewTest.php';
require __DIR__ . '/ReportFormulaTest.php';
require __DIR__ . '/PartnerMessageTest.php';
require __DIR__ . '/LedgerCursorTest.php';
require __DIR__ . '/SoapEmailPreviewTest.php';
require __DIR__ . '/GqlSnippetTest.php';
require __DIR__ . '/GqlColumnsTest.php';
require __DIR__ . '/VhPartnerDialectTest.php';
require __DIR__ . '/InsLedgerSessionTest.php';
require __DIR__ . '/VhDigestQueueTest.php';
require __DIR__ . '/VhEmailBlocksTest.php';
require __DIR__ . '/InsSharedDashboardsTest.php';
require __DIR__ . '/ServerTest.php';

echo "NexaFlow PHP worker tests (PHP " . PHP_VERSION . ", Twig " . \Twig\Environment::VERSION . ")\n";
exit(run_tests());
