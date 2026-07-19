"""Wave Link composition around the reusable Stream Dock plugin runtime."""

from __future__ import annotations

from mirabox_sdk import PluginLaunchArguments, StreamDockConnection, StreamDockPlugin

from . import actions as _actions  # noqa: F401
from .action_registry import ACTION_REGISTRY
from .contracts import ActionDependencies, WaveLinkPort


class Plugin(StreamDockPlugin[ActionDependencies]):
    """Stream Dock runtime configured with the Wave Link service and actions."""

    def __init__(
        self,
        launch_arguments: PluginLaunchArguments,
        *,
        stream_dock: StreamDockConnection,
        wave_link: WaveLinkPort,
    ) -> None:
        self.wave_link = wave_link
        super().__init__(
            launch_arguments,
            stream_dock=stream_dock,
            action_registry=ACTION_REGISTRY,
            action_dependencies=ActionDependencies(stream_dock, wave_link),
            services=(wave_link,),
        )
