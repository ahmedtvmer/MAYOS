"""A fractional effort target or cap rounds up to its minimum RIR, never down (#111)."""

import pytest

from agent.debrief import _deload_rir_cap
from core.effort import min_rir_from_rpe, min_rir_label


@pytest.mark.parametrize(
    ("target_rpe", "minimum"),
    [(9.5, 1), (8.5, 2), (7.5, 3), (6.5, 4), (5.5, 5), (8.3, 2)],
)
def test_fractional_target_rounds_up_on_every_surface(target_rpe, minimum):
    assert min_rir_from_rpe(target_rpe) == minimum
    assert min_rir_label(target_rpe) == f"≥ {minimum}"
    assert _deload_rir_cap({"intensity_cap_rpe": target_rpe}) == f"≥ {minimum}"


@pytest.mark.parametrize("target_rpe", [5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
def test_whole_target_gains_no_extra_rep(target_rpe):
    assert min_rir_from_rpe(target_rpe) == 10 - target_rpe
    # Float noise around a whole target must not add a rep either.
    assert min_rir_from_rpe(target_rpe - 1e-9) == 10 - target_rpe
