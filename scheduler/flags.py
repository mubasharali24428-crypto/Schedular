"""A2 S13 — feature flag system for gating new features behind configuration.

Flags are read from Django settings (`FEATURE_FLAGS` dict) or environment
variables (`FF_<FLAG_NAME>`). Provides `is_enabled(flag)` for runtime checks
and `require(flag)` for guard-with-404-style gating.

Usage:
    from scheduler.flags import is_enabled, require

    if is_enabled("p25_sharing"):
        ...
"""
from __future__ import annotations

import os
from typing import Any

_DEFAULT_FLAGS = {
    "p25_sharing": False,
    "p11_cpsat": False,
    "p21_flag_links": True,
    "p95_pilot": False,
    "s11_engine": False,
}


def _get_flags() -> dict:
    """Load flags from Django settings, falling back to defaults."""
    try:
        from django.conf import settings
        user_flags = getattr(settings, "FEATURE_FLAGS", {})
    except Exception:
        user_flags = {}
    flags = dict(_DEFAULT_FLAGS)
    flags.update(user_flags)
    return flags


def is_enabled(flag: str) -> bool:
    """Check if a feature flag is enabled.

    Order of precedence:
    1. Environment variable FF_<FLAG> (true/1/yes/on -> True)
    2. Django settings FEATURE_FLAGS dict
    3. Default value
    """
    env_key = f"FF_{flag.upper()}"
    env_val = os.environ.get(env_key)
    if env_val is not None:
        return env_val.lower() in ("true", "1", "yes", "on")

    flags = _get_flags()
    return flags.get(flag, _DEFAULT_FLAGS.get(flag, False))


def require(flag: str) -> None:
    """Raise PermissionError-style exception if flag is disabled."""
    from solver.types import ContractError
    if not is_enabled(flag):
        raise ContractError("feature_flag", [f"feature '{flag}' is not enabled"])


def list_flags() -> dict:
    """Return all flags and their current effective state."""
    result = {}
    for flag in _DEFAULT_FLAGS:
        result[flag] = is_enabled(flag)
    return result
