"""Resolve saved target IDs against immutable snapshots without changing settings."""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.models import ALL_MIX_ID as ALL_MIX_ID
from ..domain.models import ChannelMixState, ChannelState, MixState, OutputState


@dataclass(frozen=True, slots=True)
class ChannelSelection:
    channel_id: str | None
    mix_id: str | None
    channel: ChannelState | None
    channel_mix: ChannelMixState | None

    @property
    def available(self) -> bool:
        return self.channel is not None and (
            self.mix_id == ALL_MIX_ID or self.channel_mix is not None
        )


@dataclass(frozen=True, slots=True)
class MixSelection:
    mix_id: str | None
    mix: MixState | None

    @property
    def available(self) -> bool:
        return self.mix is not None


@dataclass(frozen=True, slots=True)
class OutputSelection:
    device_id: str | None
    output_id: str | None
    output: OutputState | None

    @property
    def available(self) -> bool:
        return self.output is not None


def select_channel(
    channels: tuple[ChannelState, ...],
    channel_id: str | None = None,
    mix_id: str | None = None,
) -> ChannelSelection:
    """Default to the first channel and its first mix, or the whole channel."""
    channel = next((item for item in channels if channel_id is None or item.id == channel_id), None)
    if channel is None:
        return ChannelSelection(channel_id, mix_id, None, None)

    if mix_id is None:
        mix_id = channel.mixes[0].id if channel.mixes else ALL_MIX_ID
    if mix_id == ALL_MIX_ID:
        return ChannelSelection(channel.id, mix_id, channel, None)
    channel_mix = next((item for item in channel.mixes if item.id == mix_id), None)
    return ChannelSelection(channel.id, mix_id, channel, channel_mix)


def select_mix(mixes: tuple[MixState, ...], mix_id: str | None = None) -> MixSelection:
    """Use the first master mix only when no ID was saved."""
    mix = next((item for item in mixes if mix_id is None or item.id == mix_id), None)
    return MixSelection(mix.id if mix is not None else mix_id, mix)


def select_output(
    outputs: tuple[OutputState, ...],
    device_id: str | None = None,
    output_id: str | None = None,
) -> OutputSelection:
    """Complete partial IDs but keep an unavailable device/output pair intact."""
    output = next(
        (
            item
            for item in outputs
            if (device_id is None or item.device_id == device_id)
            and (output_id is None or item.output_id == output_id)
        ),
        None,
    )
    if output is None and outputs and (device_id is None or output_id is None):
        output = outputs[0]
    if output is None:
        return OutputSelection(device_id, output_id, None)
    return OutputSelection(output.device_id, output.output_id, output)
