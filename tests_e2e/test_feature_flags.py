"""A2 S13 — feature flag tests."""
import os
import pytest

from scheduler.flags import is_enabled, require, list_flags, _get_flags, _DEFAULT_FLAGS


def test_default_flags_exist():
    flags = _get_flags()
    assert "p25_sharing" in flags
    assert "p11_cpsat" in flags


def test_is_enabled_false_by_default():
    assert is_enabled("p25_sharing") is False
    assert is_enabled("p11_cpsat") is False
    assert is_enabled("s11_engine") is False


def test_is_enabled_true_for_active():
    assert is_enabled("p21_flag_links") is True


def test_is_enabled_unknown_flag():
    assert is_enabled("nonexistent_flag_xyz") is False


def test_is_enabled_via_environment():
    env_key = "FF_P25_SHARING"
    old = os.environ.get(env_key)
    try:
        os.environ[env_key] = "true"
        assert is_enabled("p25_sharing") is True
        os.environ[env_key] = "1"
        assert is_enabled("p25_sharing") is True
        os.environ[env_key] = "yes"
        assert is_enabled("p25_sharing") is True
        os.environ[env_key] = "on"
        assert is_enabled("p25_sharing") is True
        os.environ[env_key] = "false"
        assert is_enabled("p25_sharing") is False
        os.environ[env_key] = "0"
        assert is_enabled("p25_sharing") is False
    finally:
        if old is not None:
            os.environ[env_key] = old
        else:
            os.environ.pop(env_key, None)


def test_require_enabled():
    from scheduler.flags import _DEFAULT_FLAGS
    for flag, val in _DEFAULT_FLAGS.items():
        if val:
            require(flag)


def test_require_disabled_raises():
    from solver.types import ContractError
    with pytest.raises(ContractError):
        require("p25_sharing")


def test_list_flags():
    flags = list_flags()
    assert flags["p21_flag_links"] is True
    assert flags["p11_cpsat"] is False
    assert all(isinstance(v, bool) for v in flags.values())
