"""Infrastructure helpers: the error hierarchy, the clipboard backend chain, the log."""

from .clipboard import (
    ClipboardBackend,
    ClipboardService,
    CopyOutcome,
    NativeToolBackend,
    Osc52Backend,
    PlatformCopyTools,
    PyperclipBackend,
    default_backends,
    osc52_sequence,
)
from .errors import AppError
from .logging import (
    APP_LOG_NAME,
    MASK,
    RedactingFilter,
    add_secret_mask,
    redact,
    reset_secret_masks,
    setup_logging,
)

__all__ = [
    "APP_LOG_NAME",
    "MASK",
    "AppError",
    "ClipboardBackend",
    "ClipboardService",
    "CopyOutcome",
    "NativeToolBackend",
    "Osc52Backend",
    "PlatformCopyTools",
    "PyperclipBackend",
    "RedactingFilter",
    "add_secret_mask",
    "default_backends",
    "osc52_sequence",
    "redact",
    "reset_secret_masks",
    "setup_logging",
]
