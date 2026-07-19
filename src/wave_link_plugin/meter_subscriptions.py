"""Demand-driven Wave Link level-meter subscription lifecycle."""

from __future__ import annotations

import logging
import threading
from typing import Literal

from wavelink_adapter import WaveLinkClient

from .contracts import ChannelState, MixState, OutputState

logger = logging.getLogger(__name__)

MeterKind = Literal["channel", "mix", "output"]


class MeterSubscriptionManager:
    """Tracks active meter consumers and subscriptions for one client session."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active_kinds: set[MeterKind] = set()
        self._channel_meters: set[tuple[str, str | None]] = set()
        self._mix_meters: set[str] = set()
        self._output_meters: set[str] = set()

    def set_active(self, meter_kind: MeterKind, active: bool) -> None:
        """Record whether the plugin currently consumes one meter stream."""
        with self._lock:
            if active:
                self._active_kinds.add(meter_kind)
            else:
                self._active_kinds.discard(meter_kind)

    def reset_session(self) -> None:
        """Forget subscriptions owned by a disconnected client session."""
        with self._lock:
            self._channel_meters.clear()
            self._mix_meters.clear()
            self._output_meters.clear()

    async def sync_channels(
        self,
        client: WaveLinkClient,
        channels: tuple[ChannelState, ...],
    ) -> None:
        with self._lock:
            active = "channel" in self._active_kinds
            subscribed = set(self._channel_meters)
        desired = (
            {
                (channel.id, mix_id)
                for channel in channels
                for mix_id in (None, *(channel_mix.id for channel_mix in channel.mixes))
            }
            if active
            else set()
        )

        def sort_key(meter: tuple[str, str | None]) -> tuple[str, str]:
            return meter[0], meter[1] or ""

        for channel_id, mix_id in sorted(desired - subscribed, key=sort_key):
            try:
                await client.subscribe_level_meter("channel", channel_id, sub_id=mix_id)
            except Exception as exc:
                logger.warning(
                    "Cannot subscribe to Wave Link level meter for %s/%s: %s",
                    channel_id,
                    mix_id or "all",
                    exc,
                )
            else:
                with self._lock:
                    self._channel_meters.add((channel_id, mix_id))

        for channel_id, mix_id in sorted(subscribed - desired, key=sort_key):
            try:
                await client.subscribe_level_meter(
                    "channel",
                    channel_id,
                    False,
                    sub_id=mix_id,
                )
            except Exception as exc:
                logger.warning(
                    "Cannot unsubscribe from Wave Link level meter for %s/%s: %s",
                    channel_id,
                    mix_id or "all",
                    exc,
                )
            else:
                with self._lock:
                    self._channel_meters.discard((channel_id, mix_id))

    async def sync_mixes(
        self,
        client: WaveLinkClient,
        mixes: tuple[MixState, ...],
    ) -> None:
        with self._lock:
            active = "mix" in self._active_kinds
            subscribed = set(self._mix_meters)
        desired = {mix.id for mix in mixes} if active else set()

        for mix_id in sorted(desired - subscribed):
            try:
                await client.subscribe_level_meter("mix", mix_id)
            except Exception as exc:
                logger.warning(
                    "Cannot subscribe to Wave Link level meter for mix %s: %s",
                    mix_id,
                    exc,
                )
            else:
                with self._lock:
                    self._mix_meters.add(mix_id)

        for mix_id in sorted(subscribed - desired):
            try:
                await client.subscribe_level_meter("mix", mix_id, False)
            except Exception as exc:
                logger.warning(
                    "Cannot unsubscribe from Wave Link level meter for mix %s: %s",
                    mix_id,
                    exc,
                )
            else:
                with self._lock:
                    self._mix_meters.discard(mix_id)

    async def sync_outputs(
        self,
        client: WaveLinkClient,
        outputs: tuple[OutputState, ...],
    ) -> None:
        with self._lock:
            active = "output" in self._active_kinds
            subscribed = set(self._output_meters)
        desired = {output.output_id for output in outputs} if active else set()

        for output_id in sorted(desired - subscribed):
            try:
                await client.subscribe_level_meter("output", output_id)
            except Exception as exc:
                logger.warning(
                    "Cannot subscribe to Wave Link level meter for output %s: %s",
                    output_id,
                    exc,
                )
            else:
                with self._lock:
                    self._output_meters.add(output_id)

        for output_id in sorted(subscribed - desired):
            try:
                await client.subscribe_level_meter("output", output_id, False)
            except Exception as exc:
                logger.warning(
                    "Cannot unsubscribe from Wave Link level meter for output %s: %s",
                    output_id,
                    exc,
                )
            else:
                with self._lock:
                    self._output_meters.discard(output_id)
