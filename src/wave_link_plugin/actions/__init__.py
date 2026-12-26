"""Action registrations included in the plugin bundle."""

from .channel_control import ChannelControlAction
from .mix_level import MixLevelAction
from .output_level import OutputLevelAction
from .soundboard import SoundboardAction

__all__ = ["ChannelControlAction", "MixLevelAction", "OutputLevelAction", "SoundboardAction"]
