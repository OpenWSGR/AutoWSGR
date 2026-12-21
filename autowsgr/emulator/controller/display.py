"""从 Android 的逐屏活动记录中定位游戏显示屏。"""

from __future__ import annotations

import re


_DISPLAY_HEADER = re.compile(r'^(?P<indent>\s*)Display #(?P<id>\d+)\b')
_RESUMED_ACTIVITY = re.compile(
    r'^\s*(?:mResumedActivity|topResumedActivity|Resumed)\s*[:=]\s*(?:ActivityRecord\{.+\}|null\b)'
)
_LIVE_ACTIVITY = re.compile(r'^\s*\*\s+(?:Hist\s+#\d+:\s*)?ActivityRecord\{.+\}')
_DUMP_ERROR = re.compile(r'^\s*(?:Permission Denial:|DUMP TIMEOUT\b)', re.MULTILINE)
_GLOBAL_SUMMARY = re.compile(
    r'^\s*(?:ResumedActivity|mFocusedActivity|mFocusedApp|mFocusedRootTask)\s*[:=]'
)


def find_package_display(activity_dump: str, package: str) -> int | None:
    """优先取已恢复活动的屏幕，其次取首条仍在任务栈中的游戏活动。

    有逐屏记录但找不到该包时返回 None。空输出、命令报错或未知格式抛出
    ValueError，让调用者保留当前连接，避免把查询失败当成游戏已离开该屏。
    """
    if not package:
        return None
    if _DUMP_ERROR.search(activity_dump):
        raise ValueError('dumpsys 未能返回完整的逐屏活动记录')
    component = re.compile(r'(?<![\w.])' + re.escape(package) + r'/[\w.$]+')
    current_display: int | None = None
    display_indent = 0
    candidate: int | None = None
    has_records = False
    for line in activity_dump.splitlines():
        header = _DISPLAY_HEADER.match(line)
        if header:
            current_display = int(header['id'])
            display_indent = len(header['indent'])
            continue
        if not line.strip() or current_display is None:
            continue
        # 部分 Android 的 Display 标题没有缩进，全局摘要却缩进 2 格。
        # 该独立摘要不是任何 Display 的子项，不能仅凭缩进判归属。
        if _GLOBAL_SUMMARY.match(line):
            current_display = None
            continue
        indent = len(line) - len(line.lstrip())
        if indent <= display_indent:
            current_display = None
            continue
        resumed = _RESUMED_ACTIVITY.match(line)
        if resumed or _LIVE_ACTIVITY.match(line):
            has_records = True
            if not component.search(line):
                continue
            if resumed:
                return current_display
            if candidate is None:
                candidate = current_display
    if not has_records:
        raise ValueError('无法解析 dumpsys 返回的逐屏活动记录')
    return candidate
