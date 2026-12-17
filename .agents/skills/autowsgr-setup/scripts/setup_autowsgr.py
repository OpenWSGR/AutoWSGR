"""为指定的模拟器安装或核验战舰少女 R，生成本地配置，不启动游戏。"""

from __future__ import annotations

import argparse
import io
import os
import platform
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from adbutils import adb
from adbutils._utils import adb_path
from apkInspector.axml import get_manifest
from defusedxml import ElementTree

from autowsgr.infra import UserConfig
from autowsgr.types import EmulatorType, GameAPP, OSType


if TYPE_CHECKING:
    from adbutils import AdbDevice


def _android_emulator_path(os_type: OSType) -> Path | None:
    """只检查 SDK 模拟器程序，实例名称和在线序列号需要另外确认。"""
    if os_type == OSType.windows:
        local = Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData/Local')
        default_sdk = local / 'Android/Sdk'
        executable = 'emulator.exe'
    else:
        default_sdk = Path.home() / 'Library/Android/sdk'
        executable = 'emulator'
    for root in (os.getenv('ANDROID_HOME'), os.getenv('ANDROID_SDK_ROOT'), default_sdk):
        if not root:
            continue
        binary = Path(root).expanduser() / 'emulator' / executable
        if binary.is_file() and os.access(binary, os.X_OK):
            return binary
    fallback = shutil.which(executable)
    return Path(fallback) if fallback else None


def emulator_options(os_type: OSType) -> list[tuple[EmulatorType, Path | None]]:
    """按平台推荐顺序探测常见安装位置，已确认存在的排在前面。"""
    if os_type == OSType.linux:
        raise SystemExit('请在 Windows 宿主机上检测模拟器。')
    order = [EmulatorType.mumu, EmulatorType.bluestacks]
    if os_type == OSType.windows:
        if platform.machine().lower() in {'amd64', 'x86_64'}:
            order = [
                EmulatorType.mumu,
                EmulatorType.others,
                EmulatorType.leidian,
                EmulatorType.bluestacks,
            ]
        else:
            order.insert(0, EmulatorType.leidian)
    elif os_type == OSType.macos and platform.machine() == 'arm64':
        order.insert(0, EmulatorType.others)

    options: list[tuple[EmulatorType, Path | None]] = []
    for emulator in order:
        if emulator == EmulatorType.others:
            # 复用已启动实例的通用 ADB 连接，不为 AVD 猜测端口或启动参数。
            options.append((emulator, _android_emulator_path(os_type)))
            continue
        try:
            path = Path(emulator.auto_emulator_path(os_type))
        except (OSError, ValueError):
            path = None
        options.append((emulator, path if path and path.exists() else None))
    return sorted(options, key=lambda item: item[1] is None)


def has_game(device: AdbDevice, game: GameAPP) -> bool:
    """只查询目标游戏，不读取其他应用列表。"""
    result = device.shell(['pm', 'path', game.package_name], timeout=10)
    if not result:
        return False
    if not result.startswith('package:'):
        raise SystemExit('无法确认游戏安装状态，请检查 ADB 和安卓包管理器。')
    return True


def connect_device(serial: str) -> AdbDevice:
    if ':' in serial:
        adb.connect(serial, timeout=5)
    device = adb.device(serial=serial)
    if (
        device.get_state() != 'device'
        or device.shell('getprop sys.boot_completed', timeout=10) != '1'
    ):
        raise SystemExit('目标设备未就绪，请检查启动状态和 ADB 授权。')
    return device


def list_channels(device: AdbDevice) -> None:
    """保留全部渠道，已安装优先，组内按 GameAPP 的定义顺序。"""
    options = [(game, has_game(device, game)) for game in GameAPP]
    for game, installed in sorted(options, key=lambda item: not item[1]):
        source = '可自动下载' if game == GameAPP.official else '需渠道 APK'
        print(f'{game.value}（{"已安装" if installed else source}）')


def download_official(destination: Path) -> None:
    """从官网提取当前官服直链，避免固定版本号和数 GB 内存占用。"""
    curl = shutil.which('curl')
    if not curl:
        raise SystemExit('找不到 curl，请从官网下载安卓包后使用 --apk。')
    cmd = [curl, '-q', '--fail', '--show-error', '--silent', '--connect-timeout', '20']
    page = subprocess.check_output(  # noqa: S603
        [*cmd, 'https://www.jianniang.com/index.html'],
        timeout=45,
        encoding='utf-8',
    )
    urls = set(
        re.findall(
            r'https://[a-z0-9-]+\.moefantasy\.com/unity/package/android/hm_android/[A-Za-z0-9_.-]+\.apk',
            page,
        )
    )
    if len(urls) != 1:
        raise SystemExit('官网安卓包链接不唯一或已变更，请从官网下载后使用 --apk。')
    print('正在从官网下载安装包，文件较大，请稍候。', flush=True)
    subprocess.run(  # noqa: S603
        [*cmd, '--retry', '2', '--output', str(destination), urls.pop()],
        check=True,
        timeout=3600,
    )


def check_apk(apk: Path, game: GameAPP) -> None:
    """核对清单根节点的包名，避免误匹配其他渠道共用的类名。"""
    try:
        with zipfile.ZipFile(apk) as archive:
            info = archive.getinfo('AndroidManifest.xml')
            if info.file_size > 16 * 1024 * 1024:
                raise SystemExit('APK 清单过大，请检查安装包。')
            manifest = get_manifest(io.BytesIO(archive.read(info)))
        root = ElementTree.fromstring(manifest)
    except Exception as exc:
        raise SystemExit(f'无法读取 APK 清单，请核对安装包：{apk}') from exc
    if root.tag != 'manifest' or root.get('package') != game.package_name:
        raise SystemExit(f'APK 与目标渠道不符，预期包名为 {game.package_name}。')


def install_game(device: AdbDevice, game: GameAPP, apk: Path | None) -> None:
    """限已选设备，安装后以安卓包管理器的结果为准。"""
    serial = device.serial
    if serial is None or not serial.strip():
        raise SystemExit('无法确认目标设备的 ADB 序列号，已取消安装。')
    with tempfile.TemporaryDirectory() as directory:
        if apk is None:
            if game != GameAPP.official:
                raise SystemExit('渠道服请用 --apk 指定对应官方渠道提供的 APK。')
            apk = Path(directory) / 'wsgr.apk'
            download_official(apk)
        check_apk(apk, game)
        subprocess.run(  # noqa: S603
            [adb_path(), '-s', serial, 'install', str(apk.resolve())],
            check=True,
            timeout=900,
        )
    if not has_game(device, game):
        raise SystemExit('安装后未检测到目标游戏，请检查模拟器空间和安装权限。')


def existing_config(args: argparse.Namespace) -> UserConfig | None:
    """在访问设备前确认宿主系统和配置，避免安装后才发现冲突。"""
    system = OSType.auto()
    if not args.config.exists():
        parent = args.config.parent
        if not parent.is_dir() or not os.access(parent, os.W_OK) or args.config.is_symlink():
            raise SystemExit('配置路径不可写，请用 --config 指定有效路径。')
        if system == OSType.linux and not args.emulator_path:
            raise SystemExit('WSL 新建配置需要 --emulator-path。')
        return None
    config = UserConfig.from_yaml(args.config)
    if config.emulator.serial != args.serial or config.emulator.type != args.emulator:
        raise SystemExit('已有配置与目标设备不符，请核对实例或用 --config 另选文件。')
    if args.channel != config.account.game_app:
        raise SystemExit('已有配置与指定渠道不符，请核对渠道或用 --config 另选文件。')
    return config


def create_config(path: Path, args: argparse.Namespace, game: GameAPP) -> None:
    """仅新建文件，避免覆盖已有配置或在出错时回退到默认任务。"""
    emulator = {'type': args.emulator, 'serial': args.serial}
    if args.emulator_path:
        emulator['path'] = args.emulator_path
    data = {
        'emulator': emulator,
        'account': {'game_app': game.value},
        'dock_full_mode': 0,
        'daily_automation': {
            'auto_expedition': True,
            'auto_gain_bonus': False,
            'auto_bath_repair': False,
            'auto_battle': False,
            'auto_exercise': False,
            'auto_normal_fight': False,
        },
    }
    UserConfig.model_validate(data)
    with path.open('x', encoding='utf-8') as stream:
        yaml.safe_dump(data, stream, allow_unicode=True, sort_keys=False)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--list-emulators', action='store_true', help='仅列出模拟器候选，不连接设备')
    mode.add_argument('--list-channels', action='store_true', help='仅列出目标实例的游戏渠道')
    parser.add_argument('--serial', help='目标模拟器的 ADB 序列号或地址')
    parser.add_argument('--emulator', choices=[item.value for item in EmulatorType])
    parser.add_argument('--emulator-path', help='模拟器程序路径（WSL 新建配置时必填）')
    parser.add_argument(
        '--channel', choices=[item.value for item in GameAPP], help='用户选择的游戏渠道'
    )
    parser.add_argument('--config', type=Path, default=Path('local.yaml'), help='复用或新建配置')
    mode.add_argument(
        '--install',
        action='store_true',
        help='目标渠道缺失时安装。默认核验游戏并复用或新建配置，仅查询请用 --list-channels',
    )
    parser.add_argument('--apk', type=Path, help='可信的本地 APK（渠道服安装时必填）')
    args = parser.parse_args(argv)

    if args.list_emulators:
        for emulator, path in emulator_options(OSType.auto()):
            status = f'已安装 {path}' if path else '未检测到'
            name = (
                'Android Emulator (AVD, --emulator 其他)'
                if emulator == EmulatorType.others
                else emulator.value
            )
            print(f'{name}（{status}）')
        return
    if not (args.serial or '').strip():
        parser.error('请指定 --serial')
    if args.list_channels:
        list_channels(connect_device(args.serial))
        return
    if not args.emulator or not args.channel:
        parser.error('请指定用户选择的 --emulator 和 --channel')
    if args.apk and not args.install:
        parser.error('--apk 需要配合 --install')

    config = existing_config(args)
    device = connect_device(args.serial)
    game = GameAPP(args.channel)
    if has_game(device, game):
        print('已安装，跳过下载和安装。')
    elif args.install:
        install_game(device, game, args.apk)
    else:
        raise SystemExit(f'目标设备未安装 {game.value}，可用 --install 安装。')
    if config is None:
        create_config(args.config, args, game)
    print(f'已核验 {game.value}（{game.package_name}），配置：{args.config}。请自行打开游戏登录。')


if __name__ == '__main__':
    main()
