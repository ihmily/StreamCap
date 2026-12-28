from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from streamget import StreamData

from app.core.platforms.platform_handlers.handlers import HuyaHandler


class HuyaHandlerTests(IsolatedAsyncioTestCase):
    room = "https://www.huya.com/123"

    def setUp(self):
        self.handler = HuyaHandler(record_quality="OD")
        self.client = AsyncMock()
        self.handler.live_stream = self.client
        self.web = StreamData(is_live=True, record_url="https://example.com/web.flv")
        self.app = StreamData(is_live=True, record_url="https://example.com/app.flv")

    async def test_prefers_web_stream_and_preserves_quality(self):
        self.client.fetch_stream_url.return_value = self.web
        stream = await self.handler.get_stream_info(self.room)
        assert stream is self.web
        self.client.fetch_web_stream_data.assert_awaited_once_with(url=self.room)
        self.client.fetch_stream_url.assert_awaited_once_with(self.client.fetch_web_stream_data.return_value, "OD")
        self.client.fetch_app_stream_data.assert_not_awaited()

    async def test_offline_room_does_not_trigger_another_lookup(self):
        offline = StreamData(is_live=False)
        self.client.fetch_stream_url.return_value = offline
        assert await self.handler.get_stream_info(self.room) is offline
        self.client.fetch_app_stream_data.assert_not_awaited()

    async def test_falls_back_when_web_lookup_raises(self):
        self.client.fetch_web_stream_data.side_effect = ValueError("invalid response")
        self.client.fetch_stream_url.return_value = self.app
        assert await self.handler.get_stream_info(self.room) is self.app
        self.client.fetch_app_stream_data.assert_awaited_once_with(url=self.room)
        self.client.fetch_stream_url.assert_awaited_once_with(self.client.fetch_app_stream_data.return_value, "OD")

    async def test_falls_back_when_web_stream_has_no_record_url(self):
        self.client.fetch_stream_url.side_effect = [StreamData(is_live=True), self.app]
        assert await self.handler.get_stream_info(self.room) is self.app
        self.client.fetch_app_stream_data.assert_awaited_once_with(url=self.room)
