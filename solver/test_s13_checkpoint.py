"""A2 S13 — solver checkpoint tests."""
import pytest
from solver import gen, solver


def test_checkpoint_and_restore():
    request = gen.instance(seed=41, size="small")
    original_session_count = len(request["sessions"])
    solver.checkpoint("test-checkpoint", request)

    # Restore the checkpoint and verify it has the original structure
    restored = solver.restore_checkpoint("test-checkpoint")

    assert restored["sessions"] == request["sessions"]
    assert len(restored["sessions"]) == original_session_count


def test_list_checkpoints():
    solver.checkpoint("cp-a", {"sessions": []})
    solver.checkpoint("cp-b", {"sessions": []})
    names = solver.list_checkpoints()
    assert "cp-a" in names
    assert "cp-b" in names


def test_restore_unknown_checkpoint():
    with pytest.raises(KeyError):
        solver.restore_checkpoint("does-not-exist")


def test_checkpoint_restores_home_strength():
    from solver import soft
    original = soft.home_weight()
    request = gen.instance(seed=42, size="small")

    try:
        soft.set_home_strength(3.0)
        solver.checkpoint("strength-check", request)

        soft.set_home_strength(0.5)
        assert soft.home_weight() == 0.5

        solver.restore_checkpoint("strength-check")
        assert soft.home_weight() == 3.0
    finally:
        soft.set_home_strength(original)
