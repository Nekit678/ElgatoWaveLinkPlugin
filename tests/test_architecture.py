from __future__ import annotations

import ast
import sys
import unittest
from importlib.util import resolve_name
from pathlib import Path

from wave_link_plugin import __main__, bootstrap, contracts, wave_link

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "wave_link_plugin"


class ArchitectureTests(unittest.TestCase):
    def test_cli_and_compatibility_imports_share_one_implementation(self) -> None:
        from wave_link_plugin.application.ports import WaveLinkPort
        from wave_link_plugin.domain import models
        from wave_link_plugin.infrastructure.wave_link.service import WaveLinkService

        self.assertIs(__main__.build_application, bootstrap.build_application)
        self.assertIs(bootstrap.WaveLinkService, WaveLinkService)
        self.assertIs(wave_link.WaveLinkService, WaveLinkService)
        self.assertIs(contracts.WaveLinkPort, WaveLinkPort)
        for name in ("ChannelState", "ChannelMixState", "MixState", "OutputState"):
            self.assertIs(getattr(contracts, name), getattr(models, name))

    def test_inner_layers_only_import_their_dependencies_and_standard_library(self) -> None:
        layers = {
            "domain": {"domain"},
            "application": {"application", "domain"},
            "presentation": {"presentation", "domain"},
        }
        for layer, allowed in layers.items():
            directory = PACKAGE / layer
            self.assertTrue(directory.is_dir(), layer)
            for path in directory.rglob("*.py"):
                package = ".".join(path.parent.relative_to(PACKAGE.parent).parts)
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        modules = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        name = resolve_name("." * node.level + (node.module or ""), package)
                        modules = [f"{name}.{alias.name}" for alias in node.names]
                    else:
                        continue
                    for module in modules:
                        root, _, rest = module.partition(".")
                        if root not in sys.stdlib_module_names:
                            with self.subTest(path=path.name, line=node.lineno, module=module):
                                self.assertEqual(root, PACKAGE.name)
                                self.assertIn(rest.partition(".")[0], allowed)
