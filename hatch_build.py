"""Ship the pinned MIT-licensed WSG-NCC engine without requiring GitHub at install time."""

from importlib.metadata import distribution
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


_DESTINATION = 'autowsgr/vision/_cascade_ncc'


class WsgNccBuildHook(BuildHookInterface):
    def dependencies(self) -> list[str]:
        # A wheel built from our sdist already has the complete engine.
        if (Path(self.root) / _DESTINATION / '__init__.py').is_file():
            return []
        return self.metadata.config['dependency-groups']['ncc']

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        # Editable checkouts use the ncc group installed by uv sync.
        if version == 'editable' or not self.dependencies():
            return
        # Only include Python modules, never bytecode, the gallery or the codebook.
        modules = {
            str(module.locate()): f'{_DESTINATION}/{module.relative_to("cascade_ncc").as_posix()}'
            for module in distribution('cascade-ncc').files or ()
            if module.parts[0] == 'cascade_ncc' and module.suffix == '.py'
        }
        if f'{_DESTINATION}/__init__.py' not in modules.values():
            raise RuntimeError('Missing cascade_ncc package in the build environment')
        build_data['force_include'].update(modules)
