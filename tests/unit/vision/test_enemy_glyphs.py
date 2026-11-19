"""验证主仓的游戏截图、部分匹配规则和已安装 Native 的协作。"""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from autowsgr.vision import enemy_glyphs as glyphs
from autowsgr.vision.api_dll import ApiDll


_FIXTURES = Path(__file__).resolve().parents[2] / 'fixtures' / 'enemy_glyphs'

# 锁定迁移前的识别结果，文件名中的旧预测不能当作人工标注。
_EXPECTED = {
    'decisive_G_战列.png': 'BB',
    'decisive_H_战巡.png': 'BC',
    'AP_2_115920_35.PNG': 'AP',
    'CVL1.png': 'CVL',
    'CVL2.png': 'CVL',
    'CVL3.png': 'CVL',
    'CV_0_115920_35.PNG': 'CV',
    'CV_1_115920_35.PNG': 'CV',
    'NO4.png': 'NO',
    'NO5.png': 'NO',
    'NO6.png': 'NO',
    'NO_3_115920_35.PNG': 'NO',
    'NO_4_115920_35.PNG': 'NO',
    'NO_5_115920_35.PNG': 'NO',
    'enemy_crop_0_CV_舰_001130_375.png': 'Airfield',
    'enemy_crop_1_ASDG_导战_001803_187.png': 'BBG',
    'enemy_crop_1_DD_战列_230433_156.png': 'BB',
    'enemy_crop_2_CL_轻母_230433_187.png': 'CVL',
    'enemy_crop_2_NO_155435_046.png': 'NO',
    'enemy_crop_3_CBG_unknown_155435_062.png': 'NO',
    'enemy_crop_3_CV_航战_003356_906.png': 'BBV',
    'enemy_crop_3_DD_轻巡_222057_000.png': 'CL',
    'enemy_crop_4_AADG_unknown_233602_953.png': 'NO',
}


def _read(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert('L'))


def test_replay_real_crops() -> None:
    assert {path.name for path in _FIXTURES.iterdir() if path.suffix.lower() == '.png'} == set(
        _EXPECTED
    )
    crops = [_read(_FIXTURES / filename) for filename in _EXPECTED]
    assert ApiDll().recognize_enemy(crops).split() == list(_EXPECTED.values())


def test_recognition_covers_all_templates_and_caches_them() -> None:
    samples = sorted(glyphs._TEMPLATE_DIR.glob('*.png'), key=lambda path: path.name)
    assert len(samples) == 27
    matcher, codes = glyphs._matcher()
    assert ApiDll().recognize_enemy([_read(path) for path in samples]).split() == list(codes)
    assert glyphs._matcher()[0] is matcher


def test_wiki_codes_across_a_six_slot_frame() -> None:
    crops = [
        _read(glyphs._TEMPLATE_DIR / f'{label}0.png')
        for label in ['大巡', '导战', '补给', '无', '机场']
    ]
    crops.append(np.zeros((16, 32), dtype=np.uint8))
    assert ApiDll().recognize_enemy(crops) == 'CBG BBG AP NO Airfield NO'


def test_regions_disambiguate_similar_text() -> None:
    assert glyphs._region('重巡', '轻巡') == 'left'
    assert glyphs._region('战巡', '战列') == 'right'
    assert glyphs._region('战列', '轻巡') == 'full'


@pytest.mark.parametrize('filename', ['', '空白.png', '未知0.png'])
def test_rejects_empty_or_unknown_template_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    if filename:
        (tmp_path / filename).touch()
    monkeypatch.setattr(glyphs, '_TEMPLATE_DIR', tmp_path)
    with pytest.raises(ValueError, match='舰种模板'):
        glyphs._matcher.__wrapped__()
