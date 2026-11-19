"""具名维修的时间边界与未知状态。"""

import pytest

from autowsgr.ops.repair_policy import (
    BLIND_RECHECK_SECONDS,
    RepairAction,
    RepairDecision,
    decide_repair,
    parse_repair_duration,
)


@pytest.mark.parametrize(
    ('value', 'expected'),
    [('00:00:00', 0), ('02:03:04', 7384), ('', None), ('00:60:00', None), ('2:3:4', None)],
)
def test_duration_does_not_conflate_zero_and_unknown(value: str, expected: int | None) -> None:
    assert parse_repair_duration(value) == expected


@pytest.mark.parametrize(
    ('required', 'repairing', 'seconds', 'threshold', 'expected'),
    [
        (True, False, 59, 60, RepairDecision(RepairAction.BATH)),
        (True, False, 60, 60, RepairDecision(RepairAction.QUICK)),
        (True, False, 0, 0, RepairDecision(RepairAction.QUICK)),
        (True, False, None, 0, RepairDecision(RepairAction.RECHECK)),
        (True, False, 60, None, RepairDecision(RepairAction.RECHECK)),
        (False, False, 60, 0, RepairDecision(RepairAction.NONE)),
        (None, False, 60, 0, RepairDecision(RepairAction.RECHECK)),
        (True, None, 60, 0, RepairDecision(RepairAction.RECHECK)),
        (True, True, 60, 0, RepairDecision(RepairAction.WAIT, 60)),
        (True, True, None, 0, RepairDecision(RepairAction.WAIT, BLIND_RECHECK_SECONDS)),
        (True, True, 0, 0, RepairDecision(RepairAction.RECHECK)),
    ],
)
def test_repair_requires_observed_state(
    required: bool | None,
    repairing: bool | None,
    seconds: int | None,
    threshold: int | None,
    expected: RepairDecision,
) -> None:
    assert (
        decide_repair(
            required=required,
            repairing=repairing,
            repair_seconds=seconds,
            quick_threshold_seconds=threshold,
        )
        == expected
    )


@pytest.mark.parametrize('duration', [-1, float('inf'), float('nan'), True])
def test_invalid_repair_time_is_not_authorization(duration: float) -> None:
    with pytest.raises(ValueError, match='repair_seconds'):
        decide_repair(
            required=True, repairing=False, repair_seconds=duration, quick_threshold_seconds=0
        )
