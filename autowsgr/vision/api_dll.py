from functools import lru_cache

import cv2
import numpy as np
from autowsgr_native.recognition import locate, recognize_enemy, recognize_map


_TARGET_H = 720


class ApiDll:
    def locate(self, image: np.ndarray) -> list[list[int]]:
        return locate(image)

    def recognize_enemy(self, images: list[np.ndarray]) -> str:
        return recognize_enemy(images)

    def recognize_map(self, image: np.ndarray) -> str:
        """识别地图节点，空裁图和纯色裁图返回 NUL。"""
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError('地图裁图需要三个颜色通道')
        if not image.size or np.all(image == image[0, 0]):
            return '\x00'
        h, w = image.shape[:2]
        if h > _TARGET_H:
            scale = _TARGET_H / h
            image = cv2.resize(
                image,
                (max(1, int(w * scale)), _TARGET_H),
                interpolation=cv2.INTER_AREA,
            )
        image = image.astype(np.uint8, copy=False)
        try:
            return recognize_map(image)
        except BaseException as exc:
            # Native 0.3 在找不到连通块时可能抛出 PyO3 的 PanicException。
            # 该类型不能直接导入，且不继承 Exception。只把它转为控制器可记录的错误。
            if type(exc).__module__ != 'pyo3_runtime' or type(exc).__name__ != 'PanicException':
                raise
            raise RuntimeError(f'Native 地图识别失败，{exc}') from exc


@lru_cache(maxsize=1)
def get_api_dll() -> ApiDll:
    """获取 ApiDll 单例。首次调用时加载 DLL。"""
    return ApiDll()
