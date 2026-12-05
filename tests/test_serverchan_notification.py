# ruff: noqa: PT009, PT027
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from loguru import logger

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_notification_service_module():
    module_name = "app.messages.notification_service"
    if module_name in sys.modules:
        return sys.modules[module_name]

    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        app_pkg = types.ModuleType("app")
        app_pkg.__path__ = [str(REPO_ROOT / "app")]
        messages_pkg = types.ModuleType("app.messages")
        messages_pkg.__path__ = [str(REPO_ROOT / "app" / "messages")]
        utils_pkg = types.ModuleType("app.utils")
        utils_pkg.__path__ = [str(REPO_ROOT / "app" / "utils")]
        logger_mod = types.ModuleType("app.utils.logger")
        logger_mod.logger = logger

        sys.modules.setdefault("app", app_pkg)
        sys.modules.setdefault("app.messages", messages_pkg)
        sys.modules.setdefault("app.utils", utils_pkg)
        sys.modules.setdefault("app.utils.logger", logger_mod)

        module_path = REPO_ROOT / "app" / "messages" / "notification_service.py"
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load {module_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module


notification_service_module = _load_notification_service_module()
NotificationService = notification_service_module.NotificationService


class TestServerChanNotification(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.service = NotificationService()
        self.captured_logs: list[str] = []
        self._log_sink_id = logger.add(lambda message: self.captured_logs.append(str(message)), enqueue=False)

    def tearDown(self) -> None:
        logger.remove(self._log_sink_id)

    def _patch_async_client(self, handler):
        transport = httpx.MockTransport(handler)
        real_async_client = httpx.AsyncClient

        def _factory(*args, **kwargs):
            kwargs.pop("transport", None)
            return real_async_client(*args, transport=transport, **kwargs)

        return patch.object(notification_service_module.httpx, "AsyncClient", side_effect=_factory)

    def test_build_serverchan_url_valid_keys(self) -> None:
        cases = [
            (
                "scx-12345-AbCdEfGhIjKlMnOpQrStUvWx",
                "https://12345.max.ft07.com/scx-12345-AbCdEfGhIjKlMnOpQrStUvWx.send",
            ),
            (
                "  scx-12345-AbCdEfGhIjKlMnOpQrStUvWx \t\n ",
                "https://12345.max.ft07.com/scx-12345-AbCdEfGhIjKlMnOpQrStUvWx.send",
            ),
            (
                "scx-1-a",
                "https://1.max.ft07.com/scx-1-a.send",
            ),
            (
                "scx-12345678901234567890-TokEn-Mixed_Case",
                "https://12345678901234567890.max.ft07.com/scx-12345678901234567890-TokEn-Mixed_Case.send",
            ),
            (
                "sctp12345tAbCdEf",
                "https://12345.push.ft07.com/send/sctp12345tAbCdEf.send",
            ),
            (
                "  sctp12345tAbCdEf  ",
                "https://12345.push.ft07.com/send/sctp12345tAbCdEf.send",
            ),
            (
                "SCT12345TAbCdEf",
                "https://sctapi.ftqq.com/SCT12345TAbCdEf.send",
            ),
            (
                "SCX-12345-AbCdEf",
                "https://sctapi.ftqq.com/SCX-12345-AbCdEf.send",
            ),
        ]
        for sendkey, expected_url in cases:
            with self.subTest(sendkey=sendkey):
                self.assertEqual(NotificationService.build_serverchan_url(sendkey), expected_url)

    def test_build_serverchan_url_invalid_keys(self) -> None:
        invalid_keys = [
            "",
            "   ",
            "scx-0-abc",
            "scx-01-abc",
            "scx-abc-def",
            "scx-1-",
            "scx-1",
            "scx-123456789012345678901-abc",
            "scx-1-abc\ndef",
            "sctpabc",
            "sctp12345",
            "sctp",
        ]
        for bad_key in invalid_keys:
            with self.subTest(bad_key=bad_key):
                with self.assertRaises(ValueError) as ctx:
                    NotificationService.build_serverchan_url(bad_key)
                if bad_key.strip():
                    self.assertNotIn(bad_key.strip(), str(ctx.exception))

    async def test_send_to_serverchan_routes_max_sc3_and_turbo(self) -> None:
        recorded_requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            recorded_requests.append(request)
            return httpx.Response(200, json={"code": 0, "message": "", "data": {"pushid": "1"}})

        cases = [
            (
                "  scx-12345-AbCdEfGhIjKlMnOpQrStUvWx  ",
                "https://12345.max.ft07.com/scx-12345-AbCdEfGhIjKlMnOpQrStUvWx.send",
            ),
            (
                "sctp12345tAbCdEf",
                "https://12345.push.ft07.com/send/sctp12345tAbCdEf.send",
            ),
            (
                "SCT12345TAbCdEf",
                "https://sctapi.ftqq.com/SCT12345TAbCdEf.send",
            ),
        ]

        with self._patch_async_client(handler):
            for raw_key, expected_url in cases:
                recorded_requests.clear()
                self.captured_logs.clear()
                result = await self.service.send_to_serverchan(
                    sendkey=raw_key,
                    title="Stream Started",
                    content="Room is live",
                    short="Live",
                    channel=9,
                    tags="live|alert",
                )
                self.assertEqual(len(result["success"]), 1)
                self.assertEqual(result["error"], [])
                self.assertEqual(len(recorded_requests), 1)
                req = recorded_requests[0]
                self.assertEqual(req.method, "POST")
                self.assertEqual(str(req.url), expected_url)
                self.assertEqual(req.headers.get("content-type"), "application/json")
                self.assertEqual(
                    json.loads(req.content.decode("utf-8")),
                    {
                        "title": "Stream Started",
                        "desp": "Room is live",
                        "short": "Live",
                        "channel": 9,
                        "tags": "live|alert",
                    },
                )
                trimmed = raw_key.strip()
                self.assertNotIn(trimmed, str(result))
                self.assertNotIn(trimmed, "\n".join(self.captured_logs))

    async def test_send_to_serverchan_invalid_scx_no_fallback_no_leak(self) -> None:
        recorded_requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            recorded_requests.append(request)
            return httpx.Response(200, json={"code": 0, "message": ""})

        invalid_keys = ["scx-0-abc", "scx-abc-def", "scx-1-", "scx-1", "sctpInvalid"]
        with self._patch_async_client(handler):
            for bad_key in invalid_keys:
                recorded_requests.clear()
                self.captured_logs.clear()
                result = await self.service.send_to_serverchan(sendkey=bad_key, title="t", content="c")
                self.assertEqual(recorded_requests, [], f"Should not make HTTP request for {bad_key}")
                self.assertEqual(result["success"], [])
                self.assertEqual(len(result["error"]), 1)
                self.assertNotIn(bad_key, str(result))
                self.assertNotIn("sctapi.ftqq.com", str(result))
                all_logs = "\n".join(self.captured_logs)
                self.assertNotIn(bad_key, all_logs)
                self.assertNotIn("sctapi.ftqq.com", all_logs)

    async def test_send_to_serverchan_multiple_keys_mixed(self) -> None:
        recorded_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            recorded_urls.append(str(request.url))
            return httpx.Response(200, json={"code": 0, "message": ""})

        multi = " scx-12345-AbCdEfGhIjKlMnOpQrStUvWx ， scx-0-abc , sctp12345tAbCdEf , SCT12345TAbCdEf "
        with self._patch_async_client(handler):
            result = await self.service.send_to_serverchan(sendkey=multi, title="t", content="c")

        self.assertEqual(
            recorded_urls,
            [
                "https://12345.max.ft07.com/scx-12345-AbCdEfGhIjKlMnOpQrStUvWx.send",
                "https://12345.push.ft07.com/send/sctp12345tAbCdEf.send",
                "https://sctapi.ftqq.com/SCT12345TAbCdEf.send",
            ],
        )
        self.assertEqual(len(result["success"]), 3)
        self.assertEqual(len(result["error"]), 1)

    async def test_send_to_serverchan_http_and_api_errors_do_not_leak_key(self) -> None:
        secret_key = "scx-12345-AbCdEfGhIjKlMnOpQrStUvWx"

        def http_error_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, json={"code": 403, "message": "Forbidden"})

        with self._patch_async_client(http_error_handler):
            self.captured_logs.clear()
            result = await self.service.send_to_serverchan(sendkey=secret_key, title="t", content="c")

        self.assertEqual(result["success"], [])
        self.assertEqual(len(result["error"]), 1)
        self.assertNotIn(secret_key, str(result))
        self.assertNotIn(secret_key, "\n".join(self.captured_logs))

        def api_error_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"code": 40001, "message": f"invalid key {secret_key}"})

        with self._patch_async_client(api_error_handler):
            self.captured_logs.clear()
            result = await self.service.send_to_serverchan(sendkey=secret_key, title="t", content="c")

        self.assertEqual(result["success"], [])
        self.assertEqual(len(result["error"]), 1)
        self.assertNotIn(secret_key, str(result))
        self.assertNotIn(secret_key, "\n".join(self.captured_logs))

        def network_error_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"failed to connect to {request.url}", request=request)

        with self._patch_async_client(network_error_handler):
            self.captured_logs.clear()
            result = await self.service.send_to_serverchan(sendkey=secret_key, title="t", content="c")

        self.assertEqual(result["success"], [])
        self.assertEqual(len(result["error"]), 1)
        self.assertNotIn(secret_key, str(result))
        self.assertNotIn(secret_key, "\n".join(self.captured_logs))

    async def test_send_to_serverchan_empty_or_none_sendkey(self) -> None:
        recorded_requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            recorded_requests.append(request)
            return httpx.Response(200, json={"code": 0, "message": ""})

        with self._patch_async_client(handler):
            for empty_val in ("", "   ", " , ， "):
                result = await self.service.send_to_serverchan(sendkey=empty_val, title="t", content="c")
                self.assertEqual(result, {"success": [], "error": []})
            result_none = await self.service.send_to_serverchan(sendkey=None, title="t", content="c")  # type: ignore[arg-type]
            self.assertEqual(result_none, {"success": [], "error": []})
        self.assertEqual(recorded_requests, [])


if __name__ == "__main__":
    unittest.main()
