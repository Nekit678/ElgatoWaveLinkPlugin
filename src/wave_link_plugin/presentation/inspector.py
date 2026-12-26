"""Build Property Inspector choices without changing saved target IDs."""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.models import ALL_MIX_ID, ChannelMixState, ChannelState, MixState, OutputState


@dataclass(frozen=True, slots=True)
class MixOption:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class ChannelOption:
    id: str
    name: str
    mixes: tuple[MixOption, ...]


@dataclass(frozen=True, slots=True)
class OutputOption:
    device_id: str
    output_id: str
    name: str


@dataclass(frozen=True, slots=True)
class ChannelsMessage:
    channels: tuple[ChannelOption, ...]
    selected_channel_id: str
    selected_mix_id: str


@dataclass(frozen=True, slots=True)
class MixesMessage:
    mixes: tuple[MixOption, ...]
    selected_mix_id: str


@dataclass(frozen=True, slots=True)
class OutputsMessage:
    outputs: tuple[OutputOption, ...]
    selected_device_id: str
    selected_output_id: str


def _mix_options(mixes: tuple[ChannelMixState | MixState, ...]) -> tuple[MixOption, ...]:
    return tuple(MixOption(mix.id, mix.name) for mix in mixes)


def channels_message(
    channels: tuple[ChannelState, ...],
    selected_channel_id: str | None = None,
    selected_mix_id: str | None = None,
) -> ChannelsMessage:
    all_mixes = MixOption(ALL_MIX_ID, "All")
    return ChannelsMessage(
        channels=tuple(
            ChannelOption(
                id=channel.id,
                name=channel.name,
                mixes=(all_mixes, *_mix_options(channel.mixes)),
            )
            for channel in channels
        ),
        selected_channel_id=selected_channel_id or "",
        selected_mix_id=selected_mix_id or "",
    )


def mixes_message(
    mixes: tuple[MixState, ...],
    selected_mix_id: str | None = None,
) -> MixesMessage:
    return MixesMessage(mixes=_mix_options(mixes), selected_mix_id=selected_mix_id or "")


def outputs_message(
    outputs: tuple[OutputState, ...],
    selected_device_id: str | None = None,
    selected_output_id: str | None = None,
) -> OutputsMessage:
    return OutputsMessage(
        outputs=tuple(
            OutputOption(output.device_id, output.output_id, output.name) for output in outputs
        ),
        selected_device_id=selected_device_id or "",
        selected_output_id=selected_output_id or "",
    )
