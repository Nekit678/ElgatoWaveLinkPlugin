from __future__ import annotations

import asyncio
import unittest
from typing import Any

from wavelink_adapter import Channel, ConnectionState, ImageInfo

from wave_link_plugin.contracts import ChannelState, WaveLinkPort
from wave_link_plugin.wave_link import WaveLinkService

MICROPHONE_IMAGE = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class FakeWaveLinkClient:
    def __init__(self) -> None:
        self.state = ConnectionState.DISCONNECTED
        self.channels = [
            Channel(
                id="microphone",
                name="Microphone",
                is_muted=False,
                image=ImageInfo(img_data=MICROPHONE_IMAGE),
            ),
            Channel(id="music", name="Music", is_muted=True),
        ]
        self.handlers: dict[str, list[Any]] = {}
        self.mute_calls: list[tuple[str, bool]] = []
        self.close_calls = 0

    def on_typed(self, method: str, handler: Any) -> None:
        self.handlers.setdefault(method, []).append(handler)

    def off_typed(self, method: str, handler: Any) -> bool:
        handlers = self.handlers.get(method, [])
        if handler not in handlers:
            return False
        handlers.remove(handler)
        return True

    async def connect(self) -> None:
        self.state = ConnectionState.CONNECTED

    async def close(self) -> None:
        self.close_calls += 1
        self.state = ConnectionState.DISCONNECTED

    async def get_channels(self) -> list[Channel]:
        return self.channels

    async def set_channel_mute(self, channel_id: str, muted: bool) -> None:
        self.mute_calls.append((channel_id, muted))
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel.is_muted = muted


class WaveLinkServiceAsyncTests(unittest.IsolatedAsyncioTestCase):
    def test_declares_wave_link_contract(self) -> None:
        self.assertIn(WaveLinkPort, WaveLinkService.__mro__)

    async def asyncSetUp(self) -> None:
        self.client = FakeWaveLinkClient()
        self.service = WaveLinkService(
            client_factory=lambda: self.client,  # type: ignore[arg-type]
        )
        self.service._client = self.client  # type: ignore[assignment]
        self.service._toggle_lock = asyncio.Lock()

    async def test_toggle_uses_fresh_state_and_publishes_result(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)

        first = await self.service._toggle_channel_mute("microphone")
        second = await self.service._toggle_channel_mute("microphone")

        self.assertTrue(first.is_muted)
        self.assertFalse(second.is_muted)
        self.assertEqual(first.image, MICROPHONE_IMAGE)
        self.assertEqual(second.image, MICROPHONE_IMAGE)
        self.assertEqual(
            self.client.mute_calls,
            [("microphone", True), ("microphone", False)],
        )
        self.assertEqual(snapshots[-1][0], second)

    async def test_unknown_channel_is_rejected_without_setter_call(self) -> None:
        with self.assertRaisesRegex(LookupError, "missing"):
            await self.service._toggle_channel_mute("missing")

        self.assertEqual(self.client.mute_calls, [])


class WaveLinkServiceLifecycleTests(unittest.TestCase):
    def test_background_service_connects_refreshes_and_closes(self) -> None:
        client = FakeWaveLinkClient()
        service = WaveLinkService(
            client_factory=lambda: client,  # type: ignore[arg-type]
            retry_delay=0.01,
        )

        service.start()
        try:
            channels = service.refresh_channels().result(timeout=1.0)
        finally:
            service.stop()

        self.assertEqual(channels[0].id, "microphone")
        self.assertEqual(client.close_calls, 1)


if __name__ == "__main__":
    unittest.main()
