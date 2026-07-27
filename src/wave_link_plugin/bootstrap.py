from __future__ import annotations

from mirabox_sdk import PluginLaunchArguments
from mirabox_sdk.experimental import create_experimental_stream_dock_connection

from .plugin import Plugin
from .wave_link import WaveLinkService


def build_application(
    launch_arguments: PluginLaunchArguments,
) -> Plugin:
    """Build the plugin with its concrete infrastructure adapters."""

    return Plugin(
        launch_arguments=launch_arguments,
        stream_dock=create_experimental_stream_dock_connection(launch_arguments.port),
        wave_link=WaveLinkService(),
    )
