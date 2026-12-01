'use strict';

/** An error whose message is shown to the NexaFlow user (HTTP 422). */
class UserError extends Error {
  constructor(message) {
    super(message);
    this.name = 'UserError';
    this.userFacing = true;
  }
}

module.exports = { UserError };
