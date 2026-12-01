<?php
declare(strict_types=1);

namespace NexaFlow\Worker;

/** A business error whose message is shown to the NexaFlow user (HTTP 422). */
final class UserError extends \RuntimeException
{
}
