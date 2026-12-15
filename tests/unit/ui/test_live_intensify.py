from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autowsgr.ui import live_intensify as live
from autowsgr.ui.intensify_workflow import (
    IntensifyUiState,
    IntensifyWorkflowError,
    SelectionRef,
    ShipStats,
)
from autowsgr.ui.live_intensify import (
    FixedTargetOperator,
    GridSelectionRef,
    IntensifyHomePanelObservation,
    is_intensify_confirmation,
    is_target_selector,
    read_intensify_home_panel,
)
from autowsgr.vision.ocr import OCRResult

from tests.images import FIXTURES, LIVE_INTENSIFY, read_rgb


def _fixture(name: str) -> np.ndarray:
    path = LIVE_INTENSIFY / name
    if not path.exists():
        pytest.skip(f'live intensify fixture unavailable: {path}')
    return read_rgb(path)


def test_target_selector_predicate_excludes_material_selector() -> None:
    assert is_target_selector(_fixture('live-target-selector-current.png'))
    assert not is_target_selector(_fixture('live-explicit-material-open.png'))
    assert not is_target_selector(_fixture('cetus-16448-target-current.png'))


def test_confirmation_predicate_is_intensify_specific() -> None:
    assert is_intensify_confirmation(_fixture('live-intensify-confirm-dialog.png'))
    assert not is_intensify_confirmation(_fixture('live-explicit-preview.png'))


def test_grid_reference_round_trip_and_validation() -> None:
    expected = GridSelectionRef('scan-57', 12, 1, 3, 0.425, 0.565)
    assert GridSelectionRef.parse(expected.encode('material'), 'material') == expected
    with pytest.raises(IntensifyWorkflowError, match='格式错误'):
        GridSelectionRef.parse(expected.encode('target'), 'material')


def test_fixed_target_operator_injects_scroll_input(monkeypatch: pytest.MonkeyPatch) -> None:
    stepper_type = MagicMock()
    monkeypatch.setattr(
        'autowsgr.ui.live_target_inventory.CetusTargetScanDevice',
        stepper_type,
    )
    device = MagicMock()
    scroll_input = MagicMock()
    reader = MagicMock()

    FixedTargetOperator(device, 'revision', scroll_input, reader)

    stepper_type.assert_called_once_with(device, scroll_input=scroll_input)


@pytest.fixture
def home() -> np.ndarray:
    # 已收录的强化页中，按钮未点亮，可单独判断 OCR 增益的影响。
    return read_rgb(FIXTURES / 'intensify-navigation' / 'cetus-intensify-home.png')


def _home_ocr(
    armor: str = '9', confidence: float = 0.99, gains: tuple[int, int] = (1, 5)
) -> MagicMock:
    ocr = MagicMock()
    ocr.recognize_batch.return_value = [
        [OCRResult('0', 0.99)],
        [OCRResult('+0', 0.99)],
        [],
        [],
        [OCRResult(armor, confidence)],
        [OCRResult(f'+{gains[0]}', 0.99)],
        [OCRResult('47', 0.99)],
        [OCRResult(f'+{gains[1]}', 0.99)],
    ]
    return ocr


def test_home_panel_reads_current_stats_and_preview_gains(home: np.ndarray) -> None:
    assert read_intensify_home_panel(home, _home_ocr()) == IntensifyHomePanelObservation(
        current=ShipStats(armor=9, anti_air=47),
        gains=ShipStats(armor=1, anti_air=5),
        can_intensify=True,
    )


def test_home_panel_discards_gain_when_only_a_low_confidence_number_is_available(
    home: np.ndarray,
) -> None:
    observation = read_intensify_home_panel(home, _home_ocr(confidence=0.2))
    assert observation.current.armor == 9
    assert observation.gains == ShipStats(anti_air=5)


def test_home_panel_rejects_uncertain_available_stat(home: np.ndarray) -> None:
    with pytest.raises(IntensifyWorkflowError, match='主页属性面板'):
        read_intensify_home_panel(home, _home_ocr(armor='?', confidence=0.2))


def test_home_panel_zero_gains_are_not_executable(home: np.ndarray) -> None:
    observation = read_intensify_home_panel(home, _home_ocr(gains=(0, 0)))
    assert observation.gains == ShipStats()
    assert not observation.can_intensify


def test_confirmation_needs_header_and_both_buttons() -> None:
    screen = np.zeros((540, 960, 3), dtype=np.uint8)
    screen[130:177, 280:680] = (15, 132, 228)
    screen[288:327, 309:420] = (15, 132, 228)
    assert not is_intensify_confirmation(screen)
    screen[288:327, 540:652] = (220, 45, 45)
    device = MagicMock()
    device.screenshot.return_value = screen
    assert live.LiveIntensifyStateRecognition(device).state() == IntensifyUiState.CONFIRMATION


@pytest.mark.parametrize(
    'value',
    [
        'old:0:0:0:0.1:0.4',
        'new:-1:0:0:0.1:0.4',
        'new:1:2:0:0.2:0.3',
        'new:1:0:1:0.9:0.2',
        'new:1:0:0:nan:0.2',
        'new:bad:0:1:0.2:0.3',
    ],
)
def test_material_reference_is_checked_before_any_input(value: str) -> None:
    device = MagicMock()
    operator = live.FixedMaterialOperator(device, 'new')
    with pytest.raises(IntensifyWorkflowError):
        operator.select(SelectionRef('material:' + value))
    assert not device.method_calls


@pytest.mark.parametrize(('moved', 'selected'), [(False, False), (True, False), (True, True)])
def test_material_selection_requires_scroll_progress_and_confirmation(
    moved: bool, selected: bool
) -> None:
    device = MagicMock()
    device.screenshot.return_value = np.zeros((540, 960, 3), dtype=np.uint8)
    ref = GridSelectionRef('new', 1, 0, 1, 0.2, 0.3).encode('material')
    with (
        patch.object(live, 'time'),
        patch.object(live, 'is_material_selector_screen', return_value=True),
        patch.object(live, 'has_selected_material', side_effect=[False, False, selected]),
        patch.object(live, 'AdbScrollbarStepper') as stepper,
    ):
        stepper.return_value.thumb_bounds.side_effect = [(10, 50), (20, 60) if moved else (10, 50)]
        operator = live.FixedMaterialOperator(device, 'new')
        if selected:
            operator.select(ref)
        else:
            with pytest.raises(IntensifyWorkflowError, match='无法证明' if moved else '没有推进'):
                operator.select(ref)
    if moved:
        device.click.assert_called_once_with(0.2, 0.3)
    else:
        device.click.assert_not_called()
