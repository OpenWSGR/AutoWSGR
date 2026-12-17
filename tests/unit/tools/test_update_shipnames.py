from pathlib import Path

from update_shipnames import YAML_PATH, _ships_to_yaml


def test_update_targets_repository_shipnames() -> None:
    assert Path(__file__).resolve().parents[3] / 'autowsgr/data/shipnames.yaml' == YAML_PATH


def test_wiki_ship_name_is_corrected_with_legacy_alias() -> None:
    result = _ships_to_yaml(
        [
            ('273', '塞尔弗里奇'),
            ('1273', '塞尔弗里奇'),
        ],
        {},
    )

    assert result.count('# 赛尔弗里吉') == 2
    assert result.count('  - "赛尔弗里吉"') == 2
    assert result.count('  - "塞尔弗里奇"') == 2
