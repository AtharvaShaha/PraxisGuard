"""Service-layer errors. These deliberately do not contain HTTP concepts."""


class ServiceError(Exception):
    """Base class for expected domain failures."""


class NotFound(ServiceError):
    """A requested domain object does not exist."""


class Conflict(ServiceError):
    """The requested operation conflicts with current domain state."""


class ValidationFailed(ServiceError):
    """Input failed domain validation."""


class DependencyUnavailable(ServiceError):
    """A required external or persistence dependency is unavailable."""
