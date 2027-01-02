# SPDX-License-Identifier: AGPL-3.0-only
"""Errors that are safe to show to the person using the app."""


class AppError(Exception):
    status = 400


class Missing(AppError):
    """Something is not known yet. `ask` is the question for the person."""

    def __init__(self, message: str, ask: str):
        super().__init__(message)
        self.ask = ask


class Forbidden(AppError):
    status = 403


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class ServiceError(AppError):
    """An outside service failed or refused the request."""

    status = 502

    def __init__(self, message: str, upstream_status: int | None = None):
        super().__init__(message)
        self.upstream_status = upstream_status


class Broken(ServiceError):
    """An answer of a model ended in the middle or came in a form that cannot be used. A second attempt often works."""


class UsageLimit(ServiceError):
    """A provider's limit, with a validated optional reset timestamp (UTC seconds)."""

    def __init__(self, message: str, reset_at: float | None = None):
        super().__init__(message, 429)
        self.reset_at = reset_at
