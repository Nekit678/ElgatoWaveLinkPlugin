"""Own Wave Link sessions and translate adapter events on the service loop."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace

from wavelink_adapter import (
    Channel,
    LevelMeterChanged,
    Mix,
    OutputDevice,
    OutputDevices,
    WaveLinkAdapter,
)

from ...domain.models import ChannelState, MixState, OutputState, SoundboardState
from .mapping import (
    channel_state,
    meter_level,
    mix_state,
    output_states,
    soundboard_state,
)
from .meter_subscriptions import MeterKind, MeterSubscriptionManager
from .state import WaveLinkState

logger = logging.getLogger(__name__)


def create_adapter() -> WaveLinkAdapter:
    # Each reconnect needs a new initial snapshot and new meter subscriptions.
    return WaveLinkAdapter(auto_reconnect=False)


class WaveLinkSession:
    """Bind events and commands to one adapter, even during a reconnect."""

    def __init__(self, adapter: WaveLinkAdapter, state: WaveLinkState, retry_delay: float) -> None:
        self.adapter = adapter
        self.api = adapter.api
        self._state = state
        self._meters = MeterSubscriptionManager(self.api)
        self._retry_delay = retry_delay
        self._meter_changes: dict[MeterKind, asyncio.Event] = {
            "channel": asyncio.Event(),
            "mix": asyncio.Event(),
            "output": asyncio.Event(),
        }
        self._meter_tasks: list[asyncio.Task[None]] = []
        self._soundboard_task: asyncio.Task[SoundboardState] | None = None
        self._cached_outputs: dict[tuple[str, str], OutputState] = {}
        self.outputs_ready = False

    async def start(self) -> None:
        self.api.on_typed("channelsChanged", self._on_channels_changed)
        self.api.on_typed("channelChanged", self._on_channel_changed)
        self.api.on_typed("mixesChanged", self._on_mixes_changed)
        self.api.on_typed("mixChanged", self._on_mix_changed)
        self.api.on_typed("outputDevicesChanged", self._on_outputs_changed)
        self.api.on_typed("outputDeviceChanged", self._on_output_changed)
        self.api.on_typed("levelMeterChanged", self._on_meter_changed)
        self.api.on_typed("soundChanged", self._on_soundboard_changed)
        self.api.on_typed("soundsChanged", self._on_soundboard_changed)
        self.api.on_typed("soundCategoriesChanged", self._on_soundboard_changed)
        await self.adapter.start()
        await self.api.wait_until_ready()
        await self.refresh_channels()
        if self._state.soundboard_listeners.active:
            self.request_soundboard()
        self._meter_tasks = [
            asyncio.create_task(self._maintain_meters(kind, changed), name=f"WaveLinkMeter-{kind}")
            for kind, changed in self._meter_changes.items()
        ]

    async def close(self) -> None:
        if self._soundboard_task is not None:
            self._soundboard_task.cancel()
            await asyncio.gather(self._soundboard_task, return_exceptions=True)
        for task in self._meter_tasks:
            task.cancel()
        await asyncio.gather(*self._meter_tasks, return_exceptions=True)
        await self.adapter.stop()
        self._state.publish_soundboard(SoundboardState())

    def check_ready(self) -> None:
        if not self.api.is_ready:
            raise ConnectionError("Wave Link session disconnected")

    async def refresh_channels(self) -> tuple[ChannelState, ...]:
        # Commit mixes before yielding again. A mix event or confirmed write
        # during get_channels() must win over the earlier mix response.
        await self._read_mixes()
        read = self._state.channels.begin_read()
        channels = await self.api.get_channels()
        self.check_ready()
        await self._on_channels_changed(channels, read)
        self.request_meter_sync("mix")
        return self._state.channels.current

    async def _read_mixes(self) -> None:
        read = self._state.mixes.begin_read()
        mixes = await self.api.get_mixes()
        self.check_ready()
        self._state.replace_mixes(tuple(mix_state(item) for item in mixes), read)

    async def refresh_mixes(self) -> tuple[MixState, ...]:
        await self._read_mixes()
        self.request_meter_sync("mix")
        return self._state.mixes.current

    async def refresh_outputs(self) -> tuple[OutputState, ...]:
        read = self._state.outputs.begin_read()
        devices = await self.api.get_output_devices()
        self.check_ready()
        await self._on_outputs_changed(devices, read)
        return self._state.outputs.current

    async def try_refresh_outputs(self) -> None:
        try:
            await self.refresh_outputs()
        except Exception as exc:
            logger.warning("Cannot refresh Wave Link outputs: %s", exc)

    def request_soundboard(self) -> asyncio.Task[SoundboardState]:
        # A profile can reveal many keys at once. Share the artwork download.
        if self._soundboard_task is None or self._soundboard_task.done():
            self._soundboard_task = asyncio.create_task(self._load_soundboard())
        return self._soundboard_task

    async def refresh_soundboard(self) -> SoundboardState:
        return await asyncio.shield(self.request_soundboard())

    async def _load_soundboard(self) -> SoundboardState:
        info = self.api.snapshot.application_info
        if info is not None and int(info.interface_revision) < 3:
            board = SoundboardState("unsupported")
        else:
            try:
                await self.api.get_sound_categories()
                await self.api.get_sounds()
                self.check_ready()
                board = soundboard_state(self.api.snapshot)
            except Exception as exc:
                logger.warning("Cannot refresh Wave Link Soundboard: %s", exc)
                board = SoundboardState("error")
        self._state.publish_soundboard(board)
        return board

    def _on_soundboard_changed(self, _event: object) -> None:
        # Historical notifications still reach typed handlers, but the adapter
        # only applies current changes to its snapshot.
        if self._state.soundboard.status == "ready" and self.api.is_ready:
            self._state.publish_soundboard(soundboard_state(self.api.snapshot))

    def request_meter_sync(self, kind: MeterKind) -> None:
        self._meter_changes[kind].set()

    async def _maintain_meters(self, kind: MeterKind, changed: asyncio.Event) -> None:
        # Coalesce changes during an RPC and retry failures against the latest
        # snapshot, even if the last listener has already gone away.
        while self.api.is_ready:
            changed.clear()
            confirmed = await self._sync_meters(kind)
            try:
                async with asyncio.timeout(None if confirmed else self._retry_delay):
                    await changed.wait()
            except TimeoutError:
                continue

    async def _sync_meters(self, kind: MeterKind) -> bool:
        state = self._state
        if kind == "channel":
            return await self._meters.sync_channels(
                state.channels.current if state.channel_meters.active else ()
            )
        if kind == "mix":
            return await self._meters.sync_mixes(
                state.mixes.current if state.mix_meters.active else ()
            )
        if self.outputs_ready:
            return await self._meters.sync_outputs(
                state.outputs.current if state.output_meters.active else ()
            )
        return True

    async def _on_channels_changed(self, channels: list[Channel], read: int | None = None) -> None:
        mixes = {mix.id: mix for mix in self._state.mixes.current}
        items = tuple(channel_state(item, mixes) for item in channels)
        updated = self._state.channels.reconcile(items, read)
        if updated is None:
            return
        self._state.channels.publish(updated)
        self.request_meter_sync("channel")

    async def _on_channel_changed(self, channel: Channel) -> None:
        if channel.id.startswith("remote:"):
            return
        mixes = {mix.id: mix for mix in self._state.mixes.current}
        self._state.update_channel(channel_state(channel, mixes))
        self.request_meter_sync("channel")

    async def _on_mixes_changed(self, mixes: list[Mix]) -> None:
        self._state.replace_mixes(tuple(mix_state(item) for item in mixes))
        self.request_meter_sync("mix")

    async def _on_mix_changed(self, mix: Mix) -> None:
        if mix.id.startswith("remote:"):
            return
        self._state.update_mix(mix_state(mix))
        self.request_meter_sync("mix")

    async def _on_outputs_changed(self, devices: OutputDevices, read: int | None = None) -> None:
        items = output_states(devices.output_devices)
        updated = self._state.outputs.reconcile(items, read)
        if updated is None:
            return
        if updated != items:
            # The adapter replays partial notifications over a late read in
            # its cache, but returns the original response to the caller.
            items = output_states(self.api.snapshot.output_devices)
        self._cached_outputs = {(item.device_id, item.output_id): item for item in items}
        self._state.outputs.publish(updated)
        self.outputs_ready = True
        self.request_meter_sync("output")

    async def _on_output_changed(self, device: OutputDevice) -> None:
        # Typed device events include cached siblings. The adapter only updates
        # that cache on reads and events, so it can lag behind confirmed writes.
        devices = self.api.snapshot.output_devices
        current = {
            item.output_id: item
            for item in self._state.outputs.current
            if item.device_id == device.id
        }
        changes = []
        for item in output_states(entry for entry in devices if entry.id == device.id):
            key = (item.device_id, item.output_id)
            previous = self._cached_outputs.get(key)
            if previous == item:
                continue
            self._cached_outputs[key] = item
            live = current.get(item.output_id)
            if previous is not None and live is not None:
                item = replace(
                    item,
                    level=live.level if previous.level == item.level else item.level,
                    is_muted=live.is_muted if previous.is_muted == item.is_muted else item.is_muted,
                )
            changes.append(item)
        if changes:
            self._state.merge_outputs(tuple(changes))
        self.request_meter_sync("output")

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
        session = await self.ensure_session()
        # Output discovery can be slow or temporarily unavailable. The mixer
        # can already serve commands while this initial request is in flight.
        if not session.outputs_ready:
            await session.try_refresh_outputs()
        return session

    async def ensure_session(self) -> WaveLinkSession:
        async with self._lock:
            if self._session is not None and self._session.api.is_ready:
                return self._session
            await self.close()
            session = WaveLinkSession(self._client_factory(), self._state, self._retry_delay)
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
                    if (
                        session.api.is_ready
                        and self._state.soundboard_listeners.active
                        and self._state.soundboard.status == "error"
                    ):
                        session.request_soundboard()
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
            session.request_meter_sync(kind)

    async def close(self) -> None:
        session = self._session
        self._session = None
        if session is not None:
            await session.close()
