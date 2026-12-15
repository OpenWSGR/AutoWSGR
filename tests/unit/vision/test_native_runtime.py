"""覆盖实际安装的 OpenCV 和 Native 组合，不使用识别替身。"""

import tomllib
from pathlib import Path

import cv2
import numpy as np

from autowsgr.vision.api_dll import get_api_dll


def test_only_headless_opencv_owns_cv2_in_lockfile() -> None:
    lockfile = Path(__file__).resolve().parents[3] / 'uv.lock'
    with lockfile.open('rb') as stream:
        packages = tomllib.load(stream)['package']
    opencv = {package['name'] for package in packages if package['name'].startswith('opencv-')}
    assert opencv == {'opencv-python-headless'}


def test_resize_and_recognize_with_installed_wheels() -> None:
    # 共用的 cv2 文件可能已被旧版卸载器删除，此时仅检查发行包元数据仍会通过。
    slot = cv2.resize(np.zeros((32, 64), dtype=np.uint8), (32, 16))
    image = np.zeros((40, 100, 3), dtype=np.uint8)
    image[8:25, 10:75] = [162, 98, 18]
    api = get_api_dll()
    assert api.recognize_enemy([slot]) == 'NO'
    assert api.locate(image) == [[8, 25]]


def test_blank_and_visible_map_node_with_installed_wheel() -> None:
    crop = np.zeros((540, 40, 3), dtype=np.uint8)
    api = get_api_dll()
    assert api.recognize_map(crop) == '\x00'
    crop[20:50, 10:16] = 225
    assert api.recognize_map(crop) == 'I'
