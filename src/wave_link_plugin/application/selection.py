"""Resolve saved target IDs against immutable snapshots without changing settings."""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.models import ALL_MIX_ID as ALL_MIX_ID
from ..domain.models import (
    ALL_SOUNDS,
    UNCATEGORIZED,
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
    SoundboardMode,
    SoundboardState,
    SoundCategoryState,
    SoundState,
)


@dataclass(frozen=True, slots=True)
class SoundboardSelection:
    available: bool
    sound: SoundState | None = None
    category: SoundCategoryState | None = None


def select_soundboard(
    board: SoundboardState,
    mode: SoundboardMode,
    sound_id: str | None,
    category_id: str,
    shuffled_id: str | None = None,
) -> SoundboardSelection:
    """Keep Play bound to its ID and track only this key's last Shuffle result."""
    if board.status != "ready":
        return SoundboardSelection(False)
    if mode is SoundboardMode.PLAY:
        sound = next((s for s in board.sounds if sound_id is None or s.id == sound_id), None)
        return SoundboardSelection(sound is not None, sound)

    category = next((c for c in board.categories if c.id == category_id), None)
    if category_id not in (ALL_SOUNDS, UNCATEGORIZED) and category is None:
        return SoundboardSelection(False)

    target = None if category_id == UNCATEGORIZED else category_id
    available = False
    for item in board.sounds:
        if category_id == ALL_SOUNDS or item.category_id == target:
            available = True
            if item.id == shuffled_id and item.is_playing:
                return SoundboardSelection(True, item, category)
            if shuffled_id is None:
                break
    return SoundboardSelection(available, category=category)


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
