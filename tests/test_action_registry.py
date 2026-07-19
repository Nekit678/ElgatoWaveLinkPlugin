from __future__ import annotations

import unittest
from unittest.mock import Mock

from wave_link_plugin import actions  # noqa: F401
from wave_link_plugin.action_registry import create_action, registered_action_uuids
from wave_link_plugin.actions.channel_control import ChannelControlAction
from wave_link_plugin.actions.channel_control_models import ChannelControlSettings
from wave_link_plugin.actions.mix_level import MixLevelAction
from wave_link_plugin.actions.mix_level_models import MixLevelSettings
from wave_link_plugin.actions.output_level import OutputLevelAction
from wave_link_plugin.actions.output_level_models import OutputLevelSettings
from wave_link_plugin.contracts import ActionDependencies
from wave_link_plugin.mirabox_sdk import StreamDockCommand

ACTION_UUID = "com.nekit678.wave-link.channel-control"
MIX_LEVEL_ACTION_UUID = "com.nekit678.wave-link.mix-level"
OUTPUT_LEVEL_ACTION_UUID = "com.nekit678.wave-link.output-level"


class FakeStreamDockSender:
    def send(self, _command: StreamDockCommand) -> None:
        pass


class ActionRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dependencies = ActionDependencies(FakeStreamDockSender(), Mock())

    def test_manifest_action_is_registered(self) -> None:
        self.assertIn(ACTION_UUID, registered_action_uuids())

        action = create_action(ACTION_UUID, "context", {}, self.dependencies)

        self.assertIsInstance(action, ChannelControlAction)
        self.assertEqual(action.context, "context")
        self.assertEqual(action.settings, ChannelControlSettings())

    def test_mix_level_action_is_registered(self) -> None:
        self.assertIn(MIX_LEVEL_ACTION_UUID, registered_action_uuids())

        action = create_action(MIX_LEVEL_ACTION_UUID, "context", {}, self.dependencies)

        self.assertIsInstance(action, MixLevelAction)
        self.assertEqual(action.context, "context")
        self.assertEqual(action.settings, MixLevelSettings())

    def test_output_level_action_is_registered(self) -> None:
        self.assertIn(OUTPUT_LEVEL_ACTION_UUID, registered_action_uuids())

        action = create_action(OUTPUT_LEVEL_ACTION_UUID, "context", {}, self.dependencies)

        self.assertIsInstance(action, OutputLevelAction)
        self.assertEqual(action.context, "context")
        self.assertEqual(action.settings, OutputLevelSettings())

    def test_unknown_action_is_not_created(self) -> None:
        self.assertIsNone(create_action("com.example.unknown", "context", {}, self.dependencies))


if __name__ == "__main__":
    unittest.main()
