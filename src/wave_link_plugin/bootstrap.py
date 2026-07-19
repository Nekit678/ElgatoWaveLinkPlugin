from __future__ import annotations

from mirabox_sdk import PluginLaunchArguments, WebSocketStreamDockConnection

from .plugin import Plugin
from .wave_link import WaveLinkService


def build_application(
    launch_arguments: PluginLaunchArguments,
) -> Plugin:
    """Build the plugin with its concrete infrastructure adapters."""

    return Plugin(
        launch_arguments=launch_arguments,
        stream_dock=WebSocketStreamDockConnection(launch_arguments.port),
        wave_link=WaveLinkService(),
    )
