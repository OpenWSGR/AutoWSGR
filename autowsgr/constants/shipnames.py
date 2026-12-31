import re
from collections.abc import Mapping

from .ship_metadata import BASE_SHIPNAME_GROUPS, index_names, representative_group


SHIP_NAME_SUFFIXES: tuple[str, ...] = ('·改',)
_SHIP_ALIAS_SUFFIX_RE = re.compile(r'\s*[（(][^（）()]*[)）]\s*$')


def process_dict(d: dict) -> list[str]:
    """处理 YAML 数据，提取舰船名称列表。

    预期输入格式为：
    ```yaml
    ships:
      - 舰船A
      - 舰船B
      # ...
    ```

    Parameters
    ----------
    d:
        从 YAML 文件加载的原始数据字典。
    Returns
    -------
        舰船名称列表。
    """
    result = []
    for v in d.values():
        result.extend(v)
    return result


SHIPNAME_GROUPS: dict[str, list[str]] = {
    group_id: list(names) for group_id, names in BASE_SHIPNAME_GROUPS.items()
}
_EXTRA_SHIPNAMES: list[str] = []
_SHIPNAME_TO_GROUPS = index_names(SHIPNAME_GROUPS)
# 用户可以把别名指向同名短名，不能因此把它写入任一具体编号。
_AMBIGUOUS_ALIASES: dict[str, str] = {}
SHIPNAMES: list[str] = process_dict(SHIPNAME_GROUPS)

# 决战中出现的非舰船名卡片（副官技能等）
DECISIVE_SKILL_NAMES: list[str] = ['长跑训练', '肌肉记忆', '黑科技']


def update_shipnames(extra: list[str]) -> None:
    """将额外名称添加到 :data:`SHIPNAMES` 前端（去重）。

    典型场景：决战开始时把 ``config.level1 + config.level2 + DECISIVE_SKILL_NAMES``
    合并进全局列表，后续 OCR 识别无需再临时拼接候选集。

    Parameters
    ----------
    extra:
        要添加的额外名称列表。
    """
    existing = set(_EXTRA_SHIPNAMES)
    for name in extra:
        if name not in existing:
            _EXTRA_SHIPNAMES.append(name)
            existing.add(name)
    _rebuild_shipnames()


def get_ship_name_group_ids(name: str) -> tuple[str, ...]:
    """返回该写法登记的全部编号，含用户别名所在组。"""
    return _SHIPNAME_TO_GROUPS.get(_AMBIGUOUS_ALIASES.get(name, name), ())


def get_ship_name_group_id(name: str) -> str | None:
    """返回唯一代表组，同名异舰或未登记时返回 None。"""
    return representative_group(get_ship_name_group_ids(name))


def get_ship_name_variants(name: str) -> list[str]:
    """返回同组名称；同名异舰只展开用户明确配置的文本别名。"""
    group_id = get_ship_name_group_id(name)
    if group_id is not None:
        return list(SHIPNAME_GROUPS[group_id])
    target = _AMBIGUOUS_ALIASES.get(name, name)
    # 图鉴不可用时，仍可使用所有候选都登记的同首名写法，不推断具体编号。
    groups = [SHIPNAME_GROUPS[key] for key in get_ship_name_group_ids(target)]
    variants = [target]
    if groups and len({group[0] for group in groups}) == 1:
        variants = [n for n in groups[0] if all(n in group for group in groups)]
    return [*variants, *(a for a, n in _AMBIGUOUS_ALIASES.items() if n in variants)]


def canonical_ship_name(name: str) -> str:
    """将同组名称统一为该舰船组的第一个名称。"""
    return get_ship_name_variants(name)[0]


def normalize_ship_name(value: object) -> str | None:
    """统一舰名文本，处理空值、登记别名和明确的显示后缀。"""
    if value is None:
        return None

    normalized = str(value).strip()
    if not normalized:
        return None

    normalized = canonical_ship_name(normalized)
    for suffix in SHIP_NAME_SUFFIXES:
        normalized = normalized.removesuffix(suffix)
    normalized = _SHIP_ALIAS_SUFFIX_RE.sub('', normalized).strip()
    if not normalized:
        return None
    return canonical_ship_name(normalized)


def ship_name_identity(value: object) -> str | None:
    """选舰与维修的去重键。歧义名保留文本，不猜编号，也不把不同未知名判等。"""
    normalized = normalize_ship_name(value)
    if normalized is None:
        return None
    return get_ship_name_group_id(normalized) or normalized


def expand_ship_name_candidates(candidates: list[str]) -> list[str]:
    """将候选舰名扩展为每个候选所在舰船组的全部名称。"""
    expanded: list[str] = []
    for candidate in candidates:
        for name in get_ship_name_variants(candidate):
            if name not in expanded:
                expanded.append(name)
    return expanded


def set_ship_name_aliases(aliases: Mapping[str, str]) -> None:
    """重置用户自定义名，并追加到目标标准舰名所在的舰船组。"""
    _AMBIGUOUS_ALIASES.clear()
    SHIPNAME_GROUPS.clear()
    SHIPNAME_GROUPS.update(
        {group_id: list(names) for group_id, names in BASE_SHIPNAME_GROUPS.items()},
    )
    _rebuild_shipnames()

    for alias, standard_name in aliases.items():
        group_id = get_ship_name_group_id(standard_name)
        if alias in SHIPNAMES:
            continue
        if group_id is not None:
            SHIPNAME_GROUPS[group_id].append(alias)
        elif standard_name in _SHIPNAME_TO_GROUPS:
            _AMBIGUOUS_ALIASES[alias] = standard_name
    _rebuild_shipnames()


def _rebuild_shipnames() -> None:
    """原地刷新扁平舰名列表和舰名到分组的索引。"""
    _SHIPNAME_TO_GROUPS.clear()
    _SHIPNAME_TO_GROUPS.update(index_names(SHIPNAME_GROUPS))
    grouped_names = process_dict(SHIPNAME_GROUPS)
    SHIPNAMES[:] = list(dict.fromkeys([*_EXTRA_SHIPNAMES, *grouped_names, *_AMBIGUOUS_ALIASES]))
