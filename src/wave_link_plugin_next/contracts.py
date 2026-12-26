"""Dependencies shared by Stream Dock action instances."""

from __future__ import annotations

from dataclasses import dataclass

from mirabox_sdk import StreamDockSender

from .application.ports import WaveLinkPort


@dataclass(frozen=True, slots=True)
class ActionDependencies:
    stream_dock: StreamDockSender
    wave_link: WaveLinkPort
