"""全局枚举类型定义。

所有与游戏语义相关的枚举集中于此，供各层引用。
"""

from __future__ import annotations

import enum
import os
import sys
from dataclasses import dataclass
from enum import Enum


# ── 枚举基类 ──


class BaseEnum(Enum):
    """提供更友好的中文报错信息。"""

    @classmethod
    def _missing_(cls, value: object) -> None:
        supported = ', '.join(str(m.value) for m in cls)
        raise ValueError(f'"{value}" 不是合法的 {cls.__name__} 取值。 支持: [{supported}]')


class StrEnum(str, BaseEnum):
    """字符串枚举基类。"""


class IntEnum(int, BaseEnum):
    """整数枚举基类。"""


# ── 系统 / 环境 ──


class OSType(StrEnum):
    """操作系统类型。"""

    windows = 'Windows'
    linux = 'linux'
    macos = 'macOS'

    @classmethod
    def auto(cls) -> OSType:
        """根据当前运行环境自动检测。"""
        if sys.platform.startswith('win'):
            return cls.windows
        if sys.platform == 'darwin':
            return cls.macos
        if sys.platform.startswith('linux'):
            if cls._is_wsl():
                return cls.linux
            raise ValueError('暂不支持非 WSL 的 Linux 系统')
        raise ValueError(f'不支持的操作系统: {sys.platform}')

    @staticmethod
    def _is_wsl() -> bool:
        if os.environ.get('WSL_DISTRO_NAME') or os.environ.get('WSL_INTEROP'):
            return True
        for path in ('/proc/sys/kernel/osrelease', '/proc/version'):
            try:
                with open(path, encoding='utf-8', errors='ignore') as fh:
                    if 'microsoft' in fh.read().lower():
                        return True
            except OSError:
                continue
        return False


class EmulatorType(StrEnum):
    """模拟器类型。"""

    leidian = '雷电'
    bluestacks = '蓝叠'
    mumu = 'MuMu'
    yunshouji = '云手机'
    others = '其他'

    # ── 自动检测辅助 ──

    def default_emulator_name(self, os_type: OSType) -> str:
        """返回对应操作系统下的默认 ADB serial。"""
        if os_type == OSType.windows:
            match self:
                case EmulatorType.leidian:
                    return 'emulator-5554'
                case EmulatorType.bluestacks:
                    return '127.0.0.1:5555'
                case EmulatorType.mumu:
                    return '127.0.0.1:16384'
                case _:
                    raise ValueError(
                        f'没有为 {self.value} 模拟器设置默认 emulator_name，请手动指定'
                    )
        elif os_type == OSType.macos:
            match self:
                case EmulatorType.bluestacks:
                    return '127.0.0.1:5555'
                case EmulatorType.mumu:
                    return '127.0.0.1:5555'
                case _:
                    raise ValueError(
                        f'没有为 {self.value} 模拟器设置默认 emulator_name，请手动指定'
                    )
        raise ValueError(f'没有为 {os_type} 操作系统设置默认 emulator_name，请手动指定')

    def auto_emulator_path(self, os_type: OSType) -> str:
        """自动从系统中获取模拟器可执行文件路径。"""
        dispatch = {
            OSType.windows: self._windows_auto_emulator_path,
            OSType.macos: self._macos_auto_emulator_path,
        }
        func = dispatch.get(os_type)
        if func is None:
            raise ValueError(f'没有为 {os_type} 操作系统设置 emulator_path 查找方法，请手动指定')
        return func()

    def _windows_auto_emulator_path(self) -> str:
        """Windows 下从注册表中自动识别模拟器安装路径。"""
        import winreg

        try:
            match self:
                case EmulatorType.leidian:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\leidian') as key:
                        sub_key_name = winreg.EnumKey(key, 0)
                        with winreg.OpenKey(key, sub_key_name) as sub:
                            path, _ = winreg.QueryValueEx(sub, 'InstallDir')
                            return os.path.join(path, 'dnplayer.exe')
                case EmulatorType.bluestacks:
                    for name in (r'SOFTWARE\BlueStacks_nxt_cn', r'SOFTWARE\BlueStacks_nxt'):
                        try:
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, name) as key:
                                path, _ = winreg.QueryValueEx(key, 'InstallDir')
                                return os.path.join(path, 'HD-Player.exe')
                        except FileNotFoundError:
                            continue
                    raise FileNotFoundError
                case EmulatorType.mumu:
                    try:
                        with winreg.OpenKey(
                            winreg.HKEY_LOCAL_MACHINE,
                            r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0',
                        ) as key:
                            path, _ = winreg.QueryValueEx(key, 'UninstallString')
                            return os.path.join(
                                os.path.dirname(path), 'shell', 'MuMuPlayer.exe'
                            ).strip('"')
                    except FileNotFoundError:
                        with winreg.OpenKey(
                            winreg.HKEY_LOCAL_MACHINE,
                            r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer',
                        ) as key:
                            path, _ = winreg.QueryValueEx(key, 'UninstallString')
                            return os.path.join(
                                os.path.dirname(path), 'nx_main', 'MuMuManager.exe'
                            ).strip('"')
                case _:
                    raise ValueError(f'没有为 {self.value} 设置安装路径查找方法，请手动指定')
        except FileNotFoundError:
            raise FileNotFoundError(f'没有找到 {self.value} 的安装路径') from None

    def _macos_auto_emulator_path(self) -> str:
        """macOS 下自动识别模拟器安装路径。"""
        match self:
            case EmulatorType.mumu:
                path = '/Applications/MuMuPlayer.app'
            case EmulatorType.bluestacks:
                path = '/Applications/BlueStacks.app'
            case _:
                raise ValueError(f'没有为 {self.value} 设置安装路径查找方法，请手动指定')

        if os.path.exists(path):
            return path
        home_path = os.path.expanduser(f'~{path}')
        if os.path.exists(home_path):
            return home_path
        raise FileNotFoundError(f'没有找到 {self.value} 的安装路径')


# ── 游戏概念 ──


class GameAPP(StrEnum):
    """游戏渠道服。"""

    official = '官服'
    xiaomi = '小米'
    tencent = '应用宝'

    @property
    def package_name(self) -> str:
        """返回 Android 包名。"""
        match self:
            case GameAPP.official:
                return 'com.huanmeng.zhanjian2'
            case GameAPP.xiaomi:
                return 'com.hoolai.zjsnr.mi'
            case GameAPP.tencent:
                return 'com.tencent.tmgp.zhanjian2'
            case _:
                raise ValueError(f'没有为 {self} 设置包名，请手动指定')


class ShipDamageState(IntEnum):
    """舰船血量状态。"""

    NORMAL = 0
    """正常（绿血）。"""
    MODERATE = 1
    """中破（黄血）。"""
    SEVERE = 2
    """大破（红血或空血）。"""
    REPAIRING = 3
    """准备页明确显示正在修理。"""
    NO_SHIP = -1
    """无舰船（蓝色空位）。"""


class RepairMode(IntEnum):
    """修理策略。"""

    moderate_damage = 1
    """中破就修"""
    severe_damage = 2
    """大破才修"""
    repairing = 3
    """正在修理中"""


class FightCondition(IntEnum):
    """战况选择（出征前）。"""

    steady_advance = 1
    """稳步前进"""
    firepower_forever = 2
    """火力万岁"""
    caution = 3
    """小心翼翼"""
    aim = 4
    """瞄准"""
    search_formation = 5
    """搜索阵型"""

    @property
    def relative_click_position(self) -> tuple[float, float]:
        """对应的相对点击坐标 (x, y)。"""
        positions: dict[int, tuple[float, float]] = {
            1: (0.215, 0.409),
            2: (0.461, 0.531),
            3: (0.783, 0.362),
            4: (0.198, 0.764),
            5: (0.763, 0.740),
        }
        return positions[self.value]


class Formation(IntEnum):
    """阵型选择。"""

    single_column = 1
    """单纵阵"""
    double_column = 2
    """复纵阵"""
    circular = 3
    """轮型阵"""
    wedge = 4
    """梯形阵"""
    single_horizontal = 5
    """单横阵"""

    @property
    def relative_position(self) -> tuple[float, float]:
        """阵型按钮的相对坐标 (x, y)。"""
        return 0.597, self.value * 0.185 - 0.037


@dataclass
class FleetSelection:
    """战备舰队获取界面中单个可选项的信息。

    Attributes
    ----------
    name:
        舰船或技能名称。
    cost:
        购买所需分数。
    click_position:
        卡片点击位置 (相对坐标)。
    """

    name: str
    cost: int
    click_position: tuple[float, float]


class SearchEnemyAction(StrEnum):
    """索敌后可执行的动作。"""

    no_action = 'no_action'
    retreat = 'retreat'
    detour = 'detour'
    refresh = 'refresh'


class _VesselLabel(StrEnum):
    """中文简称用作枚举值。玩家舰种直接使用成员名作为百科缩写。"""

    full_name: str
    _code: str | None

    def __new__(cls, label: str, full_name: str, code: str | None = None):
        member = str.__new__(cls, label)
        member._value_ = label
        member.full_name = full_name
        member._code = code
        return member

    @property
    def code(self) -> str:
        """百科缩写，保留敌方专属项的大小写和标点。"""
        return self._code or self.name


@enum.unique
class EnemyOnlyType(_VesselLabel):
    """只出现在敌方的舰种和设施，不可用于玩家编队。

    名称和缩写以[舰 R 百科的舰船类型表](https://www.zjsnrwiki.com/wiki/舰船类型)为准。
    """

    ELITE = '旗舰', '旗舰', 'Elite'
    """旗舰。"""
    FORTRESS = '要塞', '岸防要塞', 'Fortress'
    """要塞（岸防要塞）。"""
    PORT = '港口', '海军基地', 'Port'
    """港口（海军基地）。"""
    AIRFIELD = '机场', '空军基地', 'Airfield'
    """机场（空军基地）。"""
    TUNER = '调谐', '调谐舰', '?'
    """调谐（调谐舰）。"""


@enum.unique
class ShipType(_VesselLabel):
    """玩家舰种使用百科缩写作成员名，中文简称作值。OTHER 表示未分类。

    名称和缩写以[舰 R 百科的舰船类型表](https://www.zjsnrwiki.com/wiki/舰船类型)为准。
    """

    CV = '航母', '航空母舰'
    """航母（航空母舰）。"""
    AV = '装母', '装甲航母'
    """装母（装甲航母）。"""
    CVL = '轻母', '轻型航母'
    """轻母（轻型航母）。"""
    BB = '战列', '战列舰'
    """战列（战列舰）。"""
    BC = '战巡', '战列巡洋舰'
    """战巡（战列巡洋舰）。"""
    BBV = '航战', '航空战列舰'
    """航战（航空战列舰）。"""
    BBG = '导战', '反舰导弹战列舰'
    """导战（反舰导弹战列舰）。"""
    BG = '防战', '防空导弹战列舰'
    """防战（防空导弹战列舰）。"""
    CBG = '大巡', '导弹大型巡洋舰'
    """大巡（导弹大型巡洋舰）。"""
    CA = '重巡', '重巡洋舰'
    """重巡（重巡洋舰）。"""
    CL = '轻巡', '轻巡洋舰'
    """轻巡（轻巡洋舰）。"""
    CAV = '航巡', '航空巡洋舰'
    """航巡（航空巡洋舰）。"""
    CLT = '雷巡', '重雷装巡洋舰'
    """雷巡（重雷装巡洋舰）。"""
    KP = '导巡', '反舰导弹巡洋舰'
    """导巡（反舰导弹巡洋舰）。"""
    CG = '防巡', '防空导弹巡洋舰'
    """防巡（防空导弹巡洋舰）。"""
    DD = '驱逐', '驱逐舰'
    """驱逐（驱逐舰）。"""
    ASDG = '导驱', '反舰导弹驱逐舰'
    """导驱（反舰导弹驱逐舰）。"""
    AADG = '防驱', '防空导弹驱逐舰'
    """防驱（防空导弹驱逐舰）。"""
    BM = '重炮', '浅水重炮舰'
    """重炮（浅水重炮舰）。"""
    SS = '潜艇', '潜水艇'
    """潜艇（潜水艇）。"""
    SC = '炮潜', '重炮潜艇'
    """炮潜（重炮潜艇）。"""
    SSG = '导潜', '导弹潜艇'
    """导潜（导弹潜艇）。"""
    AP = '补给', '补给舰'
    """补给（补给舰）。"""
    OTHER = '其他', '其他'
    """其他或未知舰种，不属于玩家可编队舰种。"""

    @property
    def relative_position_in_destroy(self) -> tuple[float, float]:
        """拆解界面中该舰种按钮的相对坐标。"""
        if self not in _DESTROY_FILTER_POSITIONS:
            raise ValueError(f'{self.value}没有对应的解装筛选按钮')
        return _DESTROY_FILTER_POSITIONS[self]


# 建造 → 解装 → 添加 → 类型。按 1280x720 实测按钮中心逐行记录。
# 最后一排只有大巡、导战、防战。左侧的「其他」是国籍筛选项。
_DESTROY_FILTER_POSITIONS = {
    ship: (x / 1280, y / 720)
    for y, row in (
        (141, (ShipType.CV, ShipType.CVL, ShipType.AV, ShipType.BB, ShipType.BBV)),
        (208, (ShipType.BC, ShipType.CA, ShipType.CAV, ShipType.CLT, ShipType.CL)),
        (274, (ShipType.BM, ShipType.DD, ShipType.SSG, ShipType.SS, ShipType.SC)),
        (342, (ShipType.AP, ShipType.ASDG, ShipType.AADG, ShipType.KP, ShipType.CG)),
        (407, (ShipType.CBG, ShipType.BBG, ShipType.BG)),
    )
    for x, ship in zip((711, 828, 947, 1066, 1186)[: len(row)], row, strict=True)
}


class DestroyShipWorkMode(IntEnum):
    """解装范围: ``destroy_ship_types`` 列表的用途。"""

    all = 0
    """拆解全部 (不按舰种分类, 走快速拆解路线)"""
    destroy_only = 1
    """拆解舰种 (只拆列表内舰种)"""
    keep_only = 2
    """保留舰种 (列表内舰种保留, 其余全拆)"""

    disable = 0  # 旧成员名, 等价 all
    include = 1  # 旧成员名, 等价 destroy_only
    exclude = 2  # 旧成员名, 等价 keep_only


class DockFullAction(IntEnum):
    """船坞满处理模式。"""

    disable = 0
    """关闭（不处理）"""
    destroy = 1
    """自动解装"""
    intensify = 2
    """自动强化"""
    auto = 3
    """自动混合（先强化后解装）"""


class ConditionFlag(StrEnum):
    """战斗流程状态标记。"""

    DOCK_FULL = 'dock is full'
    """船坞已满且未设置自动解装"""
    FIGHT_END = 'fight end'
    """战斗结束标志"""
    FIGHT_CONTINUE = 'fight continue'
    """战斗继续"""
    OPERATION_SUCCESS = 'success'
    """战斗流程正常结束"""
    BATTLE_TIMES_EXCEED = 'out of times'
    """战斗次数用尽"""
    SKIP_FIGHT = 'skip fight'
    """跳过战斗"""
    SL = 'SL'
    """需要 / 进行了 SL 操作"""
    ACTION_FAILED = 'action failed'
    """操作失败 (子任务异常, 调度器捕获后结束本子任务; 不属于成功/耗尽标志,
    故触发器 on_done 不会计入完成次数、不会误判耗尽)"""


class PageName(StrEnum):
    """游戏页面名称。"""

    MAIN = '主页面'
    """主页面"""
    MAP = '地图页面'
    """地图页面"""
    BATTLE_PREP = '出征准备'
    """出征准备"""
    SIDEBAR = '侧边栏'
    """侧边栏"""
    MISSION = '任务页面'
    """任务页面"""
    BACKYARD = '后院页面'
    """后院页面"""
    BATH = '浴室页面'
    """浴室页面"""
    CANTEEN = '食堂页面'
    """食堂页面"""
    CHOOSE_REPAIR = '选择修理页面'
    """选择修理页面"""
    BUILD = '建造页面'
    """建造页面"""
    INTENSIFY = '强化页面'
    """强化页面"""
    FRIEND = '好友页面'
    """好友页面"""
    DECISIVE_BATTLE = '决战页面'
    """决战页面"""
    CHOOSE_SHIP = '选择舰船页面'
    """选择舰船页面"""

    EVENT_MAP = '活动页面'
    """活动地图页面"""


class DecisiveEntryStatus(StrEnum):
    """决战总览页入口状态。

    进入决战总览页后，根据当前章节的进度状态匹配以下四种之一:

    - ``CANT_FIGHT``: 无法出击 (条件不满足)
    - ``CHALLENGING``: 挑战中 (当前章节正在进行)
    - ``REFRESHED``: 已刷新 (有存档进度可继续)
    - ``REFRESH``: 可重置 (显示"重置关卡"按钮)
    """

    CANT_FIGHT = 'cant_fight'
    """无法出击 — 条件不满足。"""

    CHALLENGING = 'challenging'
    """挑战中 — 当前章节正在进行。"""

    REFRESHED = 'refreshed'
    """已刷新 — 有存档进度，可使用上次舰队继续。"""

    REFRESH = 'refresh'
    """可重置 — 显示"重置关卡"按钮，需使用磁盘重置。"""


class DecisivePhase(enum.Enum):
    """决战过程的宏观阶段。

    状态转移图::

        INIT → ENTER_MAP
        ENTER_MAP → WAITING_FOR_MAP
        WAITING_FOR_MAP → USE_LAST_FLEET | DOCK_FULL
                        | CHOOSE_FLEET | ADVANCE_CHOICE | PREPARE_COMBAT
        USE_LAST_FLEET → WAITING_FOR_MAP
        DOCK_FULL → ENTER_MAP (解装后重进) | FINISHED (无法解装)
        CHOOSE_FLEET → RETREAT | PREPARE_COMBAT
        ADVANCE_CHOICE → CHOOSE_FLEET
        PREPARE_COMBAT → IN_COMBAT → NODE_RESULT
        NODE_RESULT →  STAGE_CLEAR | CHOOSE_FLEET | ADVANCE_CHOICE
        STAGE_CLEAR → ENTER_MAP (下一小关) | CHAPTER_CLEAR
        CHAPTER_CLEAR → FINISHED
        RETREAT → ENTER_MAP (重置后重来)
        LEAVE → FINISHED
    """

    INIT = enum.auto()
    """初始状态，未进入决战。"""

    ENTER_MAP = enum.auto()
    """正在从总览页进入/重进地图。"""

    WAITING_FOR_MAP = enum.auto()
    """等待地图页加载 — 每轮截图检测一次，由主循环驱动重试。"""

    USE_LAST_FLEET = enum.auto()
    """选择上次舰队 — 进入已有进度的章节时弹出的确认按钮。"""

    CHOOSE_FLEET = enum.auto()
    """战备舰队获取 overlay 弹出，选择购买舰船。"""

    ADVANCE_CHOICE = enum.auto()
    """选择前进点 overlay (分支路径)。"""

    PREPARE_COMBAT = enum.auto()
    """出征准备页 — 编队、修理。"""

    WAITING_FOR_REPAIR = enum.auto()
    """保留本轮进度，等待派修或到期复查。"""

    IN_COMBAT = enum.auto()
    """战斗引擎运行中。"""

    NODE_RESULT = enum.auto()
    """节点战斗结束，决定下一步。"""

    STAGE_CLEAR = enum.auto()
    """小关通关（第 1/2/3 小节结束）。"""

    CHAPTER_CLEAR = enum.auto()
    """大关通关（3 个小节全部完成）。"""

    RETREAT = enum.auto()
    """撤退中 (清空进度重来)。"""

    LEAVE = enum.auto()
    """暂离 (保存进度退出)。"""

    DOCK_FULL = enum.auto()
    """进入地图时检测到船坞已满。"""

    FINISHED = enum.auto()
    """本轮决战完成。"""
