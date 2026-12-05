import asyncio
import base64
import re
import smtplib
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Optional

import httpx

from ..utils.logger import logger

_SERVERCHAN_MAX_PATTERN = re.compile(r"^scx-([1-9][0-9]{0,19})-(.+)$")
_SERVERCHAN3_PATTERN = re.compile(r"^sctp(\d+)t")


class NotificationService:
    def __init__(self):
        self.headers = {"Content-Type": "application/json"}

    async def _async_post(
        self,
        url: str,
        json_data: dict[str, Any],
        proxy: str | None = None,
        redact_url: bool = False,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(proxy=proxy) as client:
                response = await client.post(url, json=json_data, headers=self.headers)
                response.raise_for_status()
                return response.json()
        except Exception as e:
            if redact_url:
                err_msg = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else type(e).__name__
                logger.info(f"Push failed, Error message: {err_msg}")
                return {"error": err_msg}
            logger.info(f"Push failed, push address: {url},  Error message: {e}")
            return {"error": str(e)}

    async def send_to_dingtalk(
        self, url: str, content: str, number: Optional[str] = None, is_atall: bool = False
    ) -> dict[str, list[str]]:
        results = {"success": [], "error": []}
        api_list = [u.strip() for u in url.replace("，", ",").split(",") if u.strip()]
        for api in api_list:
            json_data = {
                "msgtype": "text",
                "text": {"content": content},
                "at": {"atMobiles": [number] if number else [], "isAtAll": is_atall},
            }
            resp = await self._async_post(api, json_data)
            if resp.get("errcode") == 0:
                results["success"].append(api)
            else:
                results["error"].append(api)
        return results

    async def send_to_wechat(self, url: str, title: str, content: str) -> dict[str, Any]:
        results = {"success": [], "error": []}
        api_list = url.replace("，", ",").split(",") if url.strip() else []
        for api in api_list:
            json_data = {"title": title, "content": content}
            resp = await self._async_post(api, json_data)
            if resp.get("code") == 200:
                results["success"].append(api)
            else:
                results["error"].append(api)
                logger.info(f"WeChat push failed, push address: {api},  Failure message: {json_data.get('msg')}")
        return results

    @staticmethod
    async def send_to_email(
        email_host: str,
        login_email: str,
        password: str,
        sender_email: str,
        sender_name: str,
        to_email: str,
        title: str,
        content: str,
        smtp_port: str | None = None,
        open_ssl: bool = True,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        receivers = [address.strip() for address in (to_email or "").replace("，", ",").split(",") if address.strip()]
        if not receivers:
            return {"success": [], "error": []}

        message = MIMEMultipart()
        send_name = base64.b64encode((sender_name or "").encode("utf-8")).decode()
        message["From"] = f"=?UTF-8?B?{send_name}?= <{sender_email}>"
        message["To"] = ", ".join(receivers)
        message["Subject"] = Header(title, "utf-8")
        message.attach(MIMEText(content, "plain", "utf-8"))

        def send_sync() -> dict[str, list[str]]:
            port = int(smtp_port or (465 if open_ssl else 25))
            smtp_class = smtplib.SMTP_SSL if open_ssl else smtplib.SMTP
            with smtp_class(email_host, port, timeout=timeout) as smtp_obj:
                smtp_obj.login(login_email, password)
                refused = smtp_obj.sendmail(sender_email, receivers, message.as_string())

            refused_recipients = set(refused)
            return {
                "success": [receiver for receiver in receivers if receiver not in refused_recipients],
                "error": [receiver for receiver in receivers if receiver in refused_recipients],
            }

        try:
            overall_timeout = max(timeout * 4, timeout + 5)
            return await asyncio.wait_for(asyncio.to_thread(send_sync), timeout=overall_timeout)
        except asyncio.TimeoutError:
            logger.error(f"Email push timed out, SMTP server: {email_host}")
        except (smtplib.SMTPException, OSError, ValueError) as e:
            logger.error(f"Email push failed, SMTP server: {email_host}, Error message: {e}")

        return {"success": [], "error": receivers}

    async def send_to_telegram(
        self, chat_id: int, token: str, content: str, proxy: Optional[str] = None
    ) -> dict[str, Any]:
        try:
            json_data = {"chat_id": chat_id, "text": content}
            url = "https://api.telegram.org/bot" + token + "/sendMessage"
            _resp = await self._async_post(url, json_data, proxy or None)
            return {"success": [1], "error": []}
        except Exception as e:
            logger.info(f"Telegram push failed, chat ID: {chat_id},  Error message: {e}")
            return {"success": [], "error": [1]}

    async def send_to_bark(
        self,
        api: str,
        title: str = "message",
        content: str = "test",
        level: str = "active",
        badge: int = 1,
        auto_copy: int = 1,
        sound: str = "",
        icon: str = "",
        group: str = "",
        is_archive: int = 1,
        url: str = "",
    ) -> dict[str, Any]:
        results = {"success": [], "error": []}
        api_list = api.replace("，", ",").split(",") if api.strip() else []
        for _api in api_list:
            json_data = {
                "title": title,
                "body": content,
                "level": level,
                "badge": badge,
                "autoCopy": auto_copy,
                "sound": sound,
                "icon": icon,
                "group": group,
                "isArchive": is_archive,
                "url": url,
            }
            resp = await self._async_post(_api, json_data)
            if resp.get("code") == 200:
                results["success"].append(_api)
            else:
                results["error"].append(_api)
                logger.info(f"Bark push failed, push address: {_api},  Failure message: {json_data.get('message')}")
        return results

    async def send_to_ntfy(
        self,
        api: str,
        title: str = "message",
        content: str = "test",
        tags: str = "tada",
        priority: int = 3,
        action_url: str = "",
        attach: str = "",
        filename: str = "",
        click: str = "",
        icon: str = "",
        delay: str = "",
        email: str = "",
        call: str = "",
    ) -> dict[str, Any]:
        results = {"success": [], "error": []}
        api_list = api.replace("，", ",").split(",") if api.strip() else []
        tags = tags.replace("，", ",").split(",") if tags else ["partying_face"]
        actions = [{"action": "view", "label": "view live", "url": action_url}] if action_url else []
        for _api in api_list:
            server, topic = _api.rsplit("/", maxsplit=1)
            json_data = {
                "topic": topic,
                "title": title,
                "message": content,
                "tags": tags,
                "priority": priority,
                "attach": attach,
                "filename": filename,
                "click": click,
                "actions": actions,
                "markdown": False,
                "icon": icon,
                "delay": delay,
                "email": email,
                "call": call,
            }

            resp = await self._async_post(_api, json_data)
            if "error" not in resp:
                results["success"].append(_api)
            else:
                results["error"].append(_api)
                logger.info(f"Ntfy push failed, push address: {_api},  Failure message: {json_data.get('error')}")
        return results

    @staticmethod
    def build_serverchan_url(sendkey: str) -> str:
        key = sendkey.strip()
        if not key:
            raise ValueError("ServerChan sendkey cannot be empty")
        if key.startswith("scx-"):
            match = _SERVERCHAN_MAX_PATTERN.fullmatch(key)
            if not match:
                raise ValueError("Invalid ServerChan Max sendkey format")
            uid = match.group(1)
            return f"https://{uid}.max.ft07.com/{key}.send"
        if key.startswith("sctp"):
            match = _SERVERCHAN3_PATTERN.match(key)
            if not match:
                raise ValueError("Invalid ServerChan3 sendkey format")
            num = match.group(1)
            return f"https://{num}.push.ft07.com/send/{key}.send"
        return f"https://sctapi.ftqq.com/{key}.send"

    @staticmethod
    def _mask_serverchan_key(sendkey: str) -> str:
        if sendkey.startswith("scx-"):
            return "scx-***"
        if sendkey.startswith("sctp"):
            return "sctp***"
        return "sct***"

    async def send_to_serverchan(
        self,
        sendkey: str,
        title: str = "message",
        content: str = "test",
        short: str = "",
        channel: int = 9,
        tags: str = "partying_face",
    ) -> dict[str, Any]:
        results = {"success": [], "error": []}
        sendkey_list = [k.strip() for k in (sendkey or "").replace("，", ",").split(",") if k.strip()]

        for key in sendkey_list:
            masked_key = self._mask_serverchan_key(key)
            try:
                url = self.build_serverchan_url(key)
            except ValueError as e:
                logger.error(f"ServerChan push failed ({masked_key}): {e}")
                results["error"].append(str(e))
                continue

            json_data = {"title": title, "desp": content, "short": short, "channel": channel, "tags": tags}
            resp = await self._async_post(url, json_data, redact_url=True)
            if resp.get("code") == 0:
                results["success"].append(masked_key)
            else:
                raw_err = resp.get("message") or resp.get("error") or "Unknown error"
                err_msg = str(raw_err).replace(key, "***").replace(url, "***")
                results["error"].append(err_msg)
                logger.info(f"ServerChan push failed ({masked_key}), Error message: {err_msg}")

        return results

    async def send_to_feishu(self, url: str, content: str) -> dict[str, list[str]]:
        results = {"success": [], "error": []}
        api_list = [u.strip() for u in url.replace("，", ",").split(",") if u.strip()]
        for api in api_list:
            json_data = {"msg_type": "text", "content": {"text": content}}
            resp = await self._async_post(api, json_data)
            if resp.get("msg") == "success":
                results["success"].append(api)
            else:
                results["error"].append(api)
        return results
