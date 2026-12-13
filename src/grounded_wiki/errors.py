"""Domain errors, mapped to HTTP status codes at the API boundary."""

from __future__ import annotations


class GroundedWikiError(Exception):
    """Base class for expected, user-facing failures."""

    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class ArchiveUnavailable(GroundedWikiError):
    """The ZIM archive is missing, unreadable, or not a valid archive."""

    status_code = 503
    code = "archive_unavailable"


class ArchiveHasNoIndex(GroundedWikiError):
    """The archive has no full-text index, so search cannot work."""

    status_code = 503
    code = "archive_has_no_index"


class InvalidPath(GroundedWikiError):
    """A requested entry path is empty or malformed."""

    status_code = 400
    code = "invalid_path"


class EntryNotFound(GroundedWikiError):
    """The archive has no entry for the requested path."""

    status_code = 404
    code = "entry_not_found"


class RedirectLoop(GroundedWikiError):
    """Redirection did not terminate within the configured limit."""

    status_code = 508
    code = "redirect_loop"


class UnsupportedMediaType(GroundedWikiError):
    """The entry exists but is not served by the asset endpoint."""

    status_code = 415
    code = "unsupported_media_type"


class RangeNotSatisfiable(GroundedWikiError):
    """The requested byte range is invalid for this entry."""

    status_code = 416
    code = "range_not_satisfiable"


class InvariantViolation(GroundedWikiError):
    """A unit failed the verbatim check; it must never reach the client."""

    status_code = 500
    code = "invariant_violation"


class EntryUnreadable(GroundedWikiError):
    """The archive entry exists but cannot be parsed into an article."""

    status_code = 500
    code = "entry_unreadable"


class QueryTimeout(GroundedWikiError):
    """Retrieval exceeded its cooperative deadline."""

    status_code = 504
    code = "query_timeout"
