"""Service-layer errors. These deliberately do not contain HTTP concepts."""


class ServiceError(Exception):
    """Base class for expected domain failures."""


class NotFound(ServiceError):
    """A requested domain object does not exist."""


class Conflict(ServiceError):
    """The requested operation conflicts with current domain state."""

    def __init__(self, message: str, active_run_id: str | None = None):
        super().__init__(message)
        self.active_run_id = active_run_id


class ValidationFailed(ServiceError):
    """Input failed domain validation."""


class DependencyUnavailable(ServiceError):
    """A required external or persistence dependency is unavailable."""
