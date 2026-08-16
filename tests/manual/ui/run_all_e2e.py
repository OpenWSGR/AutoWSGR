#!/usr/bin/env python
"""依次执行各页面的自动测试，每个脚本独占当前设备并输出独立日志。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.manual._cli import configure_console, pause_seconds


@dataclass
class PageResult:
    name: str
    exit_code: int
    duration_sec: float
    stdout_log: str
    stderr_log: str
    log_dir: str | None
    report_file: str | None

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


def run_e2e_test(script: Path, *, serial: str | None, debug: bool, pause: float) -> PageResult:
    """子进程隔离各页面的设备、日志配置和命令行参数。"""
    name = script.parent.name
    logs = Path('logs/e2e_all') / name
    logs.mkdir(parents=True, exist_ok=True)
    stdout = logs / 'stdout.log'
    stderr = logs / 'stderr.log'
    detail = Path('logs/e2e') / name / f'e2e_report_{name}.json'
    previous = detail.stat().st_mtime_ns if detail.exists() else None

    command = [sys.executable, str(script), '--auto', '--pause', str(pause)]
    if serial:
        command.append(serial)
    if debug:
        command.append('--debug')

    start = monotonic()
    with stdout.open('wb') as out, stderr.open('wb') as err:
        # 仅用当前解释器执行同目录下的 e2e.py，参数逐项传递，不经 shell。
        process = subprocess.run(command, stdout=out, stderr=err, check=False)  # noqa: S603

    # 连接或导航失败时没有新报告，不能把上次的成功记录放入本次汇总。
    has_report = detail.exists() and detail.stat().st_mtime_ns != previous
    return PageResult(
        name=name,
        exit_code=process.returncode,
        duration_sec=round(monotonic() - start, 3),
        stdout_log=str(stdout),
        stderr_log=str(stderr),
        log_dir=str(detail.parent) if has_report else None,
        report_file=str(detail) if has_report else None,
    )


def run_all_tests(
    root_dir: Path, *, serial: str | None, debug: bool, pause: float, output: Path
) -> int:
    scripts = sorted(root_dir.glob('*/e2e.py'))
    if not scripts:
        raise SystemExit(f'{root_dir} 下未找到页面测试')
    start = datetime.now(tz=UTC)
    results = []
    for index, script in enumerate(scripts, 1):
        print(f'[{index}/{len(scripts)}] {script.parent.name}', end=' ', flush=True)
        result = run_e2e_test(script, serial=serial, debug=debug, pause=pause)
        results.append(result)
        status = 'PASS' if result.passed else f'FAIL ({result.exit_code}) 详见 {result.stderr_log}'
        print(f'{status}  {result.duration_sec:.1f}s')

    passed = sum(r.passed for r in results)
    failed = len(results) - passed
    report = {
        'start_time': start.isoformat(),
        'end_time': datetime.now(tz=UTC).isoformat(),
        'total_tests': len(results),
        'passed': passed,
        'failed': failed,
        'results': [dict(asdict(r), passed=r.passed) for r in results],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'通过 {passed}，失败 {failed}，汇总已保存到 {output.resolve()}')
    return int(failed > 0)


def main() -> None:
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', help='ADB 设备序列号')
    parser.add_argument('--debug', action='store_true', help='启用调试日志')
    parser.add_argument('--pause', type=pause_seconds, default=1.5, help='每步等待秒数')
    parser.add_argument(
        '--output', type=Path, default=Path('logs/e2e_summary.json'), help='汇总报告路径'
    )
    # 兼容旧入口。同一设备只允许串行操作，保留其他页面的历史日志。
    parser.add_argument('--parallel', type=int, choices=[1], help=argparse.SUPPRESS)
    parser.add_argument('--no-cleanup', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    raise SystemExit(
        run_all_tests(
            Path(__file__).resolve().parent,
            serial=args.serial,
            debug=args.debug,
            pause=args.pause,
            output=args.output,
        )
    )


if __name__ == '__main__':
    main()
