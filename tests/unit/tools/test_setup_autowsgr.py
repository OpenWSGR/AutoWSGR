"""首次安装验证，不连接真实设备或下载模型。"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from autowsgr.infra import UserConfig
from autowsgr.types import EmulatorType, GameAPP, OSType

from tools import setup_autowsgr as setup


@pytest.mark.parametrize(
    ('system', 'machine', 'installed', 'expected'),
    [
        (OSType.windows, 'AMD64', [], ['MuMu', '其他', '雷电', '蓝叠']),
        (OSType.windows, 'x86_64', ['蓝叠', 'MuMu'], ['MuMu', '蓝叠', '其他', '雷电']),
        (OSType.windows, 'AMD64', ['蓝叠', '雷电'], ['雷电', '蓝叠', 'MuMu', '其他']),
        (OSType.windows, 'ARM64', [], ['雷电', 'MuMu', '蓝叠']),
        (OSType.macos, 'x86_64', ['蓝叠'], ['蓝叠', 'MuMu']),
    ],
)
def test_installed_first(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    system: OSType,
    machine: str,
    installed: list[str],
    expected: list[str],
) -> None:
    for name in installed:
        (tmp_path / name).touch()

    def find(emulator: EmulatorType, os_type: OSType) -> str:
        assert os_type == system
        if emulator == EmulatorType.leidian and emulator.value not in installed:
            raise FileNotFoundError
        return str(tmp_path / emulator.value)

    monkeypatch.setattr(EmulatorType, 'auto_emulator_path', find)
    monkeypatch.setattr(setup.platform, 'machine', lambda: machine)
    monkeypatch.setattr(setup, '_android_emulator_path', lambda _: None)
    assert [item.value for item, _ in setup.emulator_options(system)] == expected


@pytest.mark.parametrize(
    ('system', 'machine', 'sdk_installed', 'expected'),
    [
        (OSType.macos, 'arm64', True, ['AVD', 'MuMu', '蓝叠']),
        (OSType.macos, 'arm64', False, ['MuMu', 'AVD', '蓝叠']),
        (OSType.windows, 'AMD64', True, ['AVD', '雷电', 'MuMu', '蓝叠']),
        (OSType.windows, 'AMD64', False, ['雷电', 'MuMu', 'AVD', '蓝叠']),
    ],
)
def test_list_emulators_with_avd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    system: OSType,
    machine: str,
    sdk_installed: bool,
    expected: list[str],
) -> None:
    monkeypatch.setattr(OSType, 'auto', lambda: system)
    monkeypatch.setattr(setup.platform, 'machine', lambda: machine)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'Local'))
    monkeypatch.setenv('ANDROID_HOME', str(tmp_path / 'Custom SDK'))
    monkeypatch.delenv('ANDROID_SDK_ROOT', raising=False)
    monkeypatch.setattr(setup.shutil, 'which', lambda _: None)
    monkeypatch.setattr(
        EmulatorType, 'auto_emulator_path', lambda self, _: str(tmp_path / self.value)
    )
    installed = '雷电' if system == OSType.windows else 'MuMu'
    (tmp_path / installed).mkdir()
    executable = 'emulator.exe' if system == OSType.windows else 'emulator'
    binary = tmp_path / 'Custom SDK/emulator' / executable
    if sdk_installed:
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o755)
    setup.main(['--list-emulators'])
    lines = capsys.readouterr().out.splitlines()
    assert [
        'AVD' if 'Android Emulator' in line else line.split('（')[0] for line in lines
    ] == expected
    avd = lines[expected.index('AVD')]
    assert '--emulator 其他' in avd
    assert (str(binary) if sdk_installed else '未检测到') in avd


@pytest.mark.parametrize(
    ('system', 'relative_path'),
    [
        (OSType.macos, 'Library/Android/sdk/emulator/emulator'),
        (OSType.windows, 'Local/Android/Sdk/emulator/emulator.exe'),
    ],
)
def test_sdk_default_location_and_path_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, system: OSType, relative_path: str
) -> None:
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'Local'))
    monkeypatch.delenv('ANDROID_HOME', raising=False)
    monkeypatch.delenv('ANDROID_SDK_ROOT', raising=False)
    binary = tmp_path / relative_path
    fallback = tmp_path / 'bin' / binary.name
    which = Mock(return_value=str(fallback))
    monkeypatch.setattr(setup.shutil, 'which', which)
    assert setup._android_emulator_path(system) == fallback
    which.assert_called_once_with(binary.name)
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o755)
    assert setup._android_emulator_path(system) == binary
    which.assert_called_once()


ARGS = ['--serial', '127.0.0.1:5555', '--emulator', 'MuMu', '--emulator-path', '/example']


@pytest.fixture
def device(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.chdir(tmp_path)
    client = Mock()
    monkeypatch.setattr(setup, 'adb', client)
    target = client.device.return_value
    target.serial = ARGS[1]
    target.get_state.return_value = 'device'
    target.installed = set()

    def shell(cmd: str | list[str], timeout: int) -> str:
        assert timeout > 0
        if cmd == 'getprop sys.boot_completed':
            return '1'
        assert cmd[:2] == ['pm', 'path']
        return 'package:/example.apk' if cmd[-1] in target.installed else ''

    target.shell.side_effect = shell
    return target


@pytest.mark.parametrize(
    ('installed', 'expected'),
    [
        ([], ['官服', '小米', '应用宝']),
        ([GameAPP.tencent], ['应用宝', '官服', '小米']),
        ([GameAPP.tencent, GameAPP.xiaomi], ['小米', '应用宝', '官服']),
    ],
)
def test_list_channels_before_choice(
    device: Mock,
    capsys: pytest.CaptureFixture[str],
    installed: list[GameAPP],
    expected: list[str],
) -> None:
    device.installed.update(game.package_name for game in installed)
    setup.main(['--list-channels', '--serial', ARGS[1]])
    lines = capsys.readouterr().out.splitlines()
    assert [line.split('（')[0] for line in lines] == expected
    assert sum('已安装' in line for line in lines) == len(installed)
    with pytest.raises(SystemExit) as error:
        setup.main([*ARGS, '--install'])
    assert error.value.code == 2
    assert not Path('local.yaml').exists()


@pytest.mark.parametrize(
    ('platform', 'system'), [('darwin', OSType.macos), ('win32', OSType.windows)]
)
def test_avd_serial_does_not_need_tcp_connect(
    device: Mock, monkeypatch: pytest.MonkeyPatch, platform: str, system: OSType
) -> None:
    # UserConfig 的 default_factory 已持有 OSType.auto，需模拟其读取的平台。
    monkeypatch.setattr(sys, 'platform', platform)
    monkeypatch.setitem(sys.modules, 'winreg', Mock())
    client = Mock()
    client.device.return_value = device
    monkeypatch.setattr(setup, 'adb', client)
    device.serial = 'emulator-5556'
    device.installed.add(GameAPP.official.package_name)
    setup.main(['--serial', device.serial, '--emulator', '其他', '--channel', '官服'])
    client.connect.assert_not_called()
    client.device.assert_called_once_with(serial=device.serial)
    cfg = UserConfig.from_yaml(Path('local.yaml'))
    assert cfg.os_type == system
    assert cfg.emulator.type == EmulatorType.others
    assert cfg.emulator.serial == device.serial


def test_skip_installed_and_preserve_config(device: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    install = Mock()
    monkeypatch.setattr(setup, 'install_game', install)
    device.installed.add(GameAPP.xiaomi.package_name)
    setup.main([*ARGS, '--channel', '小米'])
    path = Path('local.yaml')
    cfg = UserConfig.from_yaml(path)
    assert cfg.account.game_app == GameAPP.xiaomi
    assert cfg.emulator.serial == ARGS[1]
    assert cfg.dock_full_mode == 0
    assert cfg.daily_automation is not None
    assert cfg.daily_automation.auto_expedition
    assert not cfg.daily_automation.auto_normal_fight
    original = path.read_bytes() + b'# personal settings\n'
    path.write_bytes(original)
    setup.main([*ARGS, '--channel', '小米', '--install'])
    with pytest.raises(SystemExit, match='目标设备不符'):
        setup.main(['--serial', 'emulator-5554', '--emulator', '雷电', '--channel', '小米'])
    with pytest.raises(SystemExit, match='渠道不符'):
        setup.main([*ARGS, '--channel', '官服', '--install'])
    install.assert_not_called()
    assert path.read_bytes() == original


def test_official_install_and_verify(device: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    package = GameAPP.official.package_name
    url = 'https://cdn.moefantasy.com/unity/package/android/hm_android/v1.2.apk'
    monkeypatch.setattr(setup.shutil, 'which', lambda _: '/bin/curl')
    monkeypatch.setattr(setup, 'adb_path', lambda: '/bin/adb')
    monkeypatch.setattr(setup.subprocess, 'check_output', lambda *_a, **_kw: f'href="?url={url}"')
    monkeypatch.setattr(setup, 'get_manifest', lambda _: f'<manifest package="{package}"/>')
    calls = []

    def run(cmd: list[str], *, check: bool, timeout: int) -> None:
        assert check
        assert timeout > 0
        calls.append(cmd)
        if cmd[0] == '/bin/curl':
            assert cmd[-1] == url
            with zipfile.ZipFile(cmd[cmd.index('--output') + 1], 'w') as apk:
                apk.writestr('AndroidManifest.xml', package.encode('utf-16le'))
        else:
            assert cmd[:-1] == ['/bin/adb', '-s', device.serial, 'install']
            assert Path(cmd[-1]).is_file()
            device.installed.add(package)

    monkeypatch.setattr(setup.subprocess, 'run', run)
    setup.main([*ARGS, '--channel', '官服', '--install'])
    assert device.shell.call_args.args[0] == ['pm', 'path', package]
    setup.main([*ARGS, '--channel', '官服', '--install'])
    assert len(calls) == 2
    assert not Path(calls[-1][-1]).exists()
    device.app_start.assert_not_called()


def test_channel_apk_must_match_and_verify(device: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    path = Path('渠道 安装.apk')
    manifest = (
        f'<manifest package="{GameAPP.tencent.package_name}">'
        f'<activity name="{GameAPP.xiaomi.package_name}.Common"/></manifest>'
    )
    monkeypatch.setattr(setup, 'get_manifest', lambda _: manifest)
    with zipfile.ZipFile(path, 'w') as apk:
        apk.writestr('AndroidManifest.xml', GameAPP.tencent.package_name)
    run = Mock()
    monkeypatch.setattr(setup, 'adb_path', lambda: '/bin/adb')
    monkeypatch.setattr(setup.subprocess, 'run', run)
    with pytest.raises(SystemExit, match='渠道不符'):
        setup.main([*ARGS, '--channel', '小米', '--install', '--apk', str(path)])
    run.assert_not_called()
    with pytest.raises(SystemExit, match='安装后未检测'):
        setup.main([*ARGS, '--channel', '应用宝', '--install', '--apk', str(path)])
    run.assert_called_once()
    assert device.shell.called
    assert path.exists()
    assert not Path('local.yaml').exists()


def test_no_target_no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Mock()
    monkeypatch.setattr(setup, 'adb', client)
    with pytest.raises(SystemExit):
        setup.main(['--serial', '', '--emulator', 'MuMu', '--install'])
    client.device.assert_not_called()


@pytest.mark.parametrize('serial', [None, '', '  '])
def test_no_download_without_device_serial(
    device: Mock, monkeypatch: pytest.MonkeyPatch, serial: str | None
) -> None:
    device.serial = serial
    download = Mock()
    monkeypatch.setattr(setup, 'download_official', download)
    with pytest.raises(SystemExit, match='ADB 序列号'):
        setup.install_game(device, GameAPP.official, None)
    download.assert_not_called()


def test_invalid_manifest(tmp_path: Path) -> None:
    path = tmp_path / 'invalid.apk'
    with zipfile.ZipFile(path, 'w') as apk:
        apk.writestr('other', 'no manifest')
    with pytest.raises(SystemExit, match='无法读取'):
        setup.check_apk(path, GameAPP.official)


def test_no_install_for_implicit_channel(device: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    device.installed.add(GameAPP.xiaomi.package_name)
    install = Mock()
    monkeypatch.setattr(setup, 'install_game', install)
    Path('local.yaml').write_text(
        'emulator: {type: MuMu, serial: "127.0.0.1:5555", path: /example}\n',
        encoding='utf-8',
    )
    with pytest.raises(SystemExit) as error:
        setup.main([*ARGS, '--install'])
    assert error.value.code == 2
    install.assert_not_called()


def test_invalid_setup_before_device_access(device: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(OSType, 'auto', lambda: OSType.linux)
    with pytest.raises(SystemExit, match='--emulator-path'):
        setup.main([*ARGS[:4], '--channel', '官服', '--install'])
    with pytest.raises(SystemExit, match='配置路径'):
        setup.main([*ARGS, '--config', 'missing/local.yaml', '--channel', '官服', '--install'])
    device.get_state.assert_not_called()
