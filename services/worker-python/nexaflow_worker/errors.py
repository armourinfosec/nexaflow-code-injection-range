"""Errors a lab implementation may raise."""


class UserError(Exception):
    """A business error shown to the NexaFlow user (HTTP 422)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message
