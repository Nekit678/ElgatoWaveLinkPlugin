"""Register the three action UUIDs from the Stream Dock manifest."""

from .channel_control import ChannelControlAction
from .mix_level import MixLevelAction
from .output_level import OutputLevelAction

__all__ = ["ChannelControlAction", "MixLevelAction", "OutputLevelAction"]
