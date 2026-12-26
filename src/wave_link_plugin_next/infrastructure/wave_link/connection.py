"""Own Wave Link sessions and translate adapter events on the service loop."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from wavelink_adapter import (
    Channel,
    LevelMeterChanged,
    Mix,
    OutputDevice,
    OutputDevices,
    WaveLinkAdapter,
)

from ...domain.models import ChannelState, MixState, OutputState
from .mapping import channel_state, meter_level, mix_state, output_states
from .meter_subscriptions import MeterKind, MeterSubscriptionManager
from .state import WaveLinkState

logger = logging.getLogger(__name__)


def create_adapter() -> WaveLinkAdapter:
    # Each reconnect needs a new initial snapshot and new meter subscriptions.
    return WaveLinkAdapter(auto_reconnect=False)


class WaveLinkSession:
    """Bind events and commands to one adapter, even during a reconnect."""

    def __init__(self, adapter: WaveLinkAdapter, state: WaveLinkState) -> None:
        self.adapter = adapter
        self.api = adapter.api
        self._state = state
        self._meters = MeterSubscriptionManager(self.api)
        self.outputs_ready = False

    async def start(self) -> None:
        self.api.on_typed("channelsChanged", self._on_channels_changed)
        self.api.on_typed("channelChanged", self._on_channel_changed)
        self.api.on_typed("mixesChanged", self._on_mixes_changed)
        self.api.on_typed("mixChanged", self._on_mix_changed)
        self.api.on_typed("outputDevicesChanged", self._on_outputs_changed)
        self.api.on_typed("outputDeviceChanged", self._on_output_changed)
        self.api.on_typed("levelMeterChanged", self._on_meter_changed)
        await self.adapter.start()
        await self.api.wait_until_ready()
        await self.refresh_channels()
        await self.try_refresh_outputs()

    def check_ready(self) -> None:
        if not self.api.is_ready:
            raise ConnectionError("Wave Link session disconnected")

    async def refresh_channels(self) -> tuple[ChannelState, ...]:
        # Commit mixes before yielding again. A mix event or confirmed write
        # during get_channels() must win over the earlier mix response.
        await self._read_mixes()
        channels = await self.api.get_channels()
        self.check_ready()
        await self._on_channels_changed(channels)
        await self.sync_meters("mix")
        return self._state.channels.current

    async def _read_mixes(self) -> None:
        mixes = await self.api.get_mixes()
        self.check_ready()
        self._state.replace_mixes(tuple(mix_state(item) for item in mixes))

    async def refresh_mixes(self) -> tuple[MixState, ...]:
        await self._read_mixes()
        await self.sync_meters("mix")
        return self._state.mixes.current

    async def refresh_outputs(self) -> tuple[OutputState, ...]:
        devices = await self.api.get_output_devices()
        self.check_ready()
        await self._on_outputs_changed(devices)
        return self._state.outputs.current

    async def try_refresh_outputs(self) -> None:
        try:
            await self.refresh_outputs()
        except Exception as exc:
            logger.warning("Cannot refresh Wave Link outputs: %s", exc)

    async def sync_meters(self, kind: MeterKind) -> None:
        state = self._state
        if kind == "channel":
            await self._meters.sync_channels(
                state.channels.current if state.channel_meters.active else ()
            )
        elif kind == "mix":
            await self._meters.sync_mixes(state.mixes.current if state.mix_meters.active else ())
        elif self.outputs_ready:
            await self._meters.sync_outputs(
                state.outputs.current if state.output_meters.active else ()
            )

    async def _on_channels_changed(self, channels: list[Channel]) -> None:
        mixes = {mix.id: mix for mix in self._state.mixes.current}
        self._state.channels.publish(tuple(channel_state(item, mixes) for item in channels))
        await self.sync_meters("channel")

    async def _on_channel_changed(self, channel: Channel) -> None:
        if channel.id.startswith("remote:"):
            return
        mixes = {mix.id: mix for mix in self._state.mixes.current}
        self._state.update_channel(channel_state(channel, mixes))
        await self.sync_meters("channel")

    async def _on_mixes_changed(self, mixes: list[Mix]) -> None:
        self._state.replace_mixes(tuple(mix_state(item) for item in mixes))
        await self.sync_meters("mix")

    async def _on_mix_changed(self, mix: Mix) -> None:
        if mix.id.startswith("remote:"):
            return
        self._state.update_mix(mix_state(mix))
        await self.sync_meters("mix")

    async def _on_outputs_changed(self, devices: OutputDevices) -> None:
        self._state.outputs.publish(output_states(devices.output_devices))
        self.outputs_ready = True
        await self.sync_meters("output")

    async def _on_output_changed(self, device: OutputDevice) -> None:
        # Only the changed device is authoritative. Other cached devices may
        # predate a confirmed write, or be absent during the initial refresh.
        devices = self.api.snapshot.output_devices
        self._state.merge_outputs(output_states(item for item in devices if item.id == device.id))
        await self.sync_meters("output")

    def _on_meter_changed(self, event: LevelMeterChanged) -> None:
        for meter in event.channels or ():
            self._state.channel_meters.notify(meter.id, meter.sub_id, meter_level(meter))
        for meter in event.mixes or ():
            self._state.mix_meters.notify(meter.id, meter_level(meter))
        for meter in event.output_devices or ():
            self._state.output_meters.notify(meter.id, meter_level(meter))


class WaveLinkConnection:
    """Serialize connection attempts shared by background refreshes and commands."""

    def __init__(
        self,
        state: WaveLinkState,
        client_factory: Callable[[], WaveLinkAdapter],
        retry_delay: float,
    ) -> None:
        self._state = state
        self._client_factory = client_factory
        self._retry_delay = retry_delay
        self._lock = asyncio.Lock()
        self._session: WaveLinkSession | None = None

    async def connect(self) -> WaveLinkSession:
        async with self._lock:
            if self._session is not None and self._session.api.is_ready:
                return self._session
            await self.close()
            session = WaveLinkSession(self._client_factory(), self._state)
            self._session = session
            try:
                await session.start()
            except BaseException:
                await self.close()
                raise
            logger.info("Connected to Elgato Wave Link")
            return session

    async def maintain(self) -> None:
        while True:
            try:
                session = await self.connect()
                while session.api.is_ready:
                    await asyncio.sleep(self._retry_delay)
                    if session.api.is_ready and not session.outputs_ready:
                        await session.try_refresh_outputs()
            except Exception as exc:
                logger.warning(
                    "Cannot connect to Wave Link: %s; retrying in %.1fs", exc, self._retry_delay
                )
                await asyncio.sleep(self._retry_delay)

    async def sync_meters(self, kind: MeterKind) -> None:
        session = self._session
        if session is not None and session.api.is_ready:
            await session.sync_meters(kind)

    async def close(self) -> None:
        session = self._session
        self._session = None
        if session is not None:
            await session.adapter.stop()
