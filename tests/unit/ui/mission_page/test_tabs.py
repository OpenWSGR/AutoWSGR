"""任务页在五种标签选中状态下都应能被通用导航识别。"""

import cv2
import numpy as np
import pytest

from autowsgr.types import PageName
from autowsgr.ui import get_current_page
from autowsgr.ui.mission_page import MissionPage
from autowsgr.ui.tabbed_page import get_active_tab_index

from tests.images import FIXTURES, read_rgb


@pytest.mark.parametrize(('index', 'left'), list(enumerate([156, 322, 487, 652, 817])))
@pytest.mark.parametrize('height', [540, 720, 1080])
def test_mission_page_with_each_active_tab(index: int, left: int, height: int) -> None:
    # 从未高亮的标签提取文字掩码，仅保留识别用的左侧 63% 区域。
    # 按 720p 实测位置单独绘制高亮，避免用待测模板本身生成输入。
    labels = read_rgb(FIXTURES / 'mission' / 'tab-labels.png')[:, :, 0] > 0
    frame = np.full((720, 1280, 3), (20, 34, 56), dtype=np.uint8)
    quad = np.array(
        [[left + 10, 15], [left + 153, 15], [left + 145, 54], [left + 2, 54]], dtype=np.int32
    )
    cv2.fillConvexPoly(frame, quad, (15, 132, 228))
    frame[:54, :806][labels] = 144
    screen = cv2.resize(frame, (height * 16 // 9, height))

    assert get_active_tab_index(screen) == index
    assert MissionPage.is_current_page(screen)
    assert get_current_page(screen) == PageName.MISSION
