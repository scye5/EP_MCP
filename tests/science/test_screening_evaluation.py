"""Unit tests for the Wilson score interval used in pre-registered evaluation."""

from __future__ import annotations

import pytest

from ep_mcp.services.screening_evaluation import wilson_interval


def test_wilson_interval_known_values() -> None:
    low, high = wilson_interval(8, 8)
    assert round(low, 3) == 0.676
    assert high == 1.0
    low, high = wilson_interval(5, 10)
    assert round(low, 3) == 0.237
    assert round(high, 3) == 0.763
    zero_low, zero_high = wilson_interval(0, 8)
    assert zero_low == 0.0
    assert round(zero_high, 3) == 0.324
    assert wilson_interval(0, 0) is None


def test_wilson_interval_rejects_invalid_counts() -> None:
    with pytest.raises(ValueError, match="successes"):
        wilson_interval(6, 5)
    with pytest.raises(ValueError, match="trials"):
        wilson_interval(0, -1)
