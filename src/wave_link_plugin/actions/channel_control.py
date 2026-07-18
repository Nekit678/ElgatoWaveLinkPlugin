from __future__ import annotations

from ..action import Action
from ..action_registry import register_action


@register_action("com.nekit678.wave-link.channel-control")
class ChannelControlAction(Action):
    """Starting point for channel mute and level controls."""
