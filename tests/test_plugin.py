from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from wave_link_plugin.plugin import Plugin


class PluginActionLifecycleTests(unittest.TestCase):
    @patch("wave_link_plugin.plugin.create_action")
    def test_will_appear_initializes_created_action(self, create_action: Mock) -> None:
        action = Mock()
        create_action.return_value = action
        plugin = Plugin.__new__(Plugin)
        plugin.actions = {}
        payload = {"settings": {"channelId": "microphone"}}

        plugin._create_action(
            {"action": "com.nekit678.wave-link.channel-control"},
            "context",
            payload,
        )

        self.assertIs(plugin.actions["context"], action)
        action.on_will_appear.assert_called_once_with(payload)


if __name__ == "__main__":
    unittest.main()
