"""Runtime configuration from CLI flags with environment fallbacks."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ENV_ZIM = "GROUNDED_WIKI_ZIM"
ENV_CACHE = "GROUNDED_WIKI_CACHE"
ENV_HOST = "GROUNDED_WIKI_HOST"
ENV_PORT = "GROUNDED_WIKI_PORT"
ENV_THRESHOLD = "GROUNDED_WIKI_THRESHOLD"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080


@dataclass(frozen=True)
class Settings:
    """Resolved startup configuration."""

    zim_path: Path
    cache_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    require_index: bool = True
    threshold: float | None = None

    @classmethod
    def resolve(
        cls,
        *,
        zim: str | None = None,
        cache_dir: str | None = None,
        host: str | None = None,
        port: int | None = None,
        threshold: float | None = None,
        require_index: bool = True,
    ) -> Settings:
        """Apply precedence: explicit argument, environment, default.

        Raises:
            ValueError: if no archive path is provided anywhere, the port is
                out of range, or the refusal threshold is not in 0..1.
        """
        resolved_zim = zim or os.environ.get(ENV_ZIM)
        if not resolved_zim:
            raise ValueError(
                "no archive configured: pass --zim PATH or set " + ENV_ZIM,
            )
        resolved_cache = cache_dir or os.environ.get(ENV_CACHE)
        return cls(
            zim_path=Path(resolved_zim).expanduser(),
            cache_dir=Path(resolved_cache).expanduser() if resolved_cache else Path("data/cache"),
            host=host or os.environ.get(ENV_HOST) or DEFAULT_HOST,
            port=_port(port),
            require_index=require_index,
            threshold=_threshold(threshold),
        )


def _port(explicit: int | None) -> int:
    """Resolve the port, validating both flag and environment values."""
    if explicit is not None:
        value = explicit
        source = "--port"
    else:
        raw = os.environ.get(ENV_PORT)
        if not raw:
            return DEFAULT_PORT
        source = ENV_PORT
        try:
            value = int(raw)
        except ValueError as exc:
            raise ValueError(f"{ENV_PORT} must be an integer, got {raw!r}") from exc
    if not 1 <= value <= 65535:
        raise ValueError(f"{source} must be 1-65535, got {value}")
    return value


def _threshold(explicit: float | None) -> float | None:
    """Resolve the optional refusal threshold, checking the 0..1 range."""
    if explicit is not None:
        value = explicit
        source = "--threshold"
    else:
        raw = os.environ.get(ENV_THRESHOLD)
        if not raw:
            return None
        source = ENV_THRESHOLD
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"{ENV_THRESHOLD} must be a number, got {raw!r}") from exc
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{source} must be between 0 and 1, got {value}")
    return value
