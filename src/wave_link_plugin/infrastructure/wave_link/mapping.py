"""Convert Wave Link adapter models to immutable audio states and meter samples."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from math import isfinite
from typing import TypeAlias

from wavelink_adapter import (
    Channel,
    ChannelMixUpdate,
    ChannelUpdate,
    MeterEntry,
    Mix,
    MixUpdate,
    OutputDevice,
    OutputDeviceUpdate,
    OutputDeviceUpdateResult,
    OutputUpdate,
    SetOutputDeviceParams,
    Sound,
    StateSnapshot,
)

from ...application.controls import ControlTarget
from ...domain.models import (
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
    SoundboardState,
    SoundCategoryState,
    SoundState,
)

WriteResult: TypeAlias = ChannelUpdate | MixUpdate | OutputDeviceUpdateResult


def confirmed_update(
    target: ControlTarget, result: WriteResult
) -> ChannelUpdate | ChannelMixUpdate | MixUpdate | OutputUpdate | None:
    """Find the requested target in a possibly partial or reordered reply."""
    if isinstance(result, ChannelUpdate):
        if target[0] == "channel_mix":
            return next((mix for mix in result.mixes or () if mix.identifier == target[2]), None)
        return result
    if isinstance(result, MixUpdate):
        return result
    device = result.output_device if isinstance(result, SetOutputDeviceParams) else result
    if isinstance(device, OutputDeviceUpdate) and target[0] == "output":
        return next((item for item in device.outputs or () if item.id == target[2]), None)
    return None


def _level(value: float | None) -> float:
    return max(0.0, min(1.0, value if value is not None else 0.0))


def sound_state(sound: Sound) -> SoundState:
    progress = sound.progress
    return SoundState(
        id=sound.id,
        name=sound.friendly_name or sound.id,
        category_id=sound.category_id,
        image=sound.image.img_data if sound.image else None,
        is_user_image=sound.image.is_user_image if sound.image else False,
        is_playing=bool(sound.is_playing),
        progress=_level(progress) if sound.is_playing and progress is not None else None,
    )


def soundboard_state(snapshot: StateSnapshot) -> SoundboardState:
    return SoundboardState(
        status="ready",
        sounds=tuple(
            sound_state(item) for item in snapshot.sounds if item.friendly_name is not None
        ),
        categories=tuple(
            SoundCategoryState(item.id, item.name) for item in snapshot.sound_categories
        ),
    )


def mix_state(mix: Mix) -> MixState:
    return MixState(
        id=mix.id,
        name=mix.name or mix.id,
        level=_level(mix.level),
        is_muted=bool(mix.is_muted),
        image=mix.image.img_data if mix.image is not None else None,
        image_name=mix.image.name if mix.image is not None else None,
    )


def with_mix_metadata(
    channel_mix: ChannelMixState, mixes: Mapping[str, MixState]
) -> ChannelMixState:
    """Keep the channel's own level and mute flag when the master mix changes."""
    mix = mixes.get(channel_mix.id)
    if mix is None:
        return channel_mix
    return replace(channel_mix, name=mix.name, image=mix.image, image_name=mix.image_name)


def channel_state(channel: Channel, mixes: Mapping[str, MixState]) -> ChannelState:
    channel_mixes = []
    for entry in channel.mixes or ():
        mix_id = entry.identifier
        state = ChannelMixState(
            id=mix_id,
            name=mix_id,
            level=_level(entry.level),
            is_muted=bool(entry.is_muted),
        )
        channel_mixes.append(with_mix_metadata(state, mixes))
    return ChannelState(
        id=channel.id,
        name=channel.name or channel.id,
        level=_level(channel.level),
        is_muted=bool(channel.is_muted),
        image=channel.image.img_data if channel.image is not None else None,
        mixes=tuple(channel_mixes),
    )


def output_states(devices: Iterable[OutputDevice]) -> tuple[OutputState, ...]:
    """Include the output name only when a device has multiple adjustable outputs."""
    states = []
    for device in devices:
        outputs = [output for output in device.outputs or () if output.level is not None]
        device_name = device.name or device.id
        for output in outputs:
            name = (
                device_name if len(outputs) == 1 else f"{device_name} — {output.name or output.id}"
            )
            states.append(
                OutputState(
                    device_id=device.id,
                    output_id=output.id,
                    name=name,
                    level=_level(output.level),
                    is_muted=bool(output.is_muted),
                )
            )
    return tuple(states)


def meter_level(meter: MeterEntry) -> float:
    """Return the loudest finite stereo sample on the unit scale."""
    samples = (
        sample
        for sample in (meter.level_left_percentage, meter.level_right_percentage)
        if sample is not None and isfinite(sample)
    )
    return _level(max(samples, default=0.0))
