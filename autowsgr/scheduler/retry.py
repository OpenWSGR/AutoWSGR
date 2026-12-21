"""日常调度的失败重试。每项操作独立计时，不阻塞队列。"""

from dataclasses import dataclass


@dataclass(slots=True)
class FailureBackoff:
    """按单调时钟推迟下一次尝试。连续失败从 1 分钟起翻倍，最长 10 分钟。"""

    retry_at: float = 0.0
    _delay: float = 0.0

    def fail(self, now: float, *, minimum: float = 0.0) -> float:
        self._delay = min(max(60.0, self._delay * 2), 600.0)
        delay = max(self._delay, minimum)
        self.retry_at = now + delay
        return delay

    def reset(self) -> None:
        self._delay = 0.0
        self.retry_at = 0.0
