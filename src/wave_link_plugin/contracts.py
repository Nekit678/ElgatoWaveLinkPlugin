"""Action dependencies and compatibility imports for the shared service contract."""

from __future__ import annotations

from dataclasses import dataclass

from mirabox_sdk import StreamDockSender

from .application.ports import (
    ChannelListener,
    ChannelMeterListener,
    MixListener,
    MixMeterListener,
    OutputListener,
    OutputMeterListener,
    WaveLinkPort,
)
from .domain.models import ChannelMixState, ChannelState, MixState, OutputState

__all__ = [
    "ActionDependencies",
    "ChannelListener",
    "ChannelMeterListener",
    "ChannelMixState",
    "ChannelState",
    "MixListener",
    "MixMeterListener",
    "MixState",
    "OutputListener",
    "OutputMeterListener",
    "OutputState",
    "WaveLinkPort",
]


@dataclass(frozen=True, slots=True)
class ActionDependencies:
    """Explicit dependencies available when an action instance is created."""

    stream_dock: StreamDockSender
    wave_link: WaveLinkPort
