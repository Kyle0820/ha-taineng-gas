"""接收 Shadowrocket 脚本推送的新 token。

请求：POST /api/webhook/<webhook_id>，body {"token": "<32 位十六进制>"}。
写入前先用新 token 实际登录上游并查询绑定户，上游不认可就不写入。
响应统一为 JSON：{"ok": true, "result": ...} 或 {"ok": false, "error": <code>}。
"""

from __future__ import annotations

import json
import logging
from http import HTTPStatus

from aiohttp import web

from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant

from .api import TainengApiError, TainengAuthError, async_login_and_list
from .const import CONF_TOKEN, DOMAIN, TOKEN_PATTERN, WEBHOOK_MAX_BODY

_LOGGER = logging.getLogger(__name__)


class PayloadError(Exception):
    """请求内容不合法。"""

    def __init__(self, code: str, status: HTTPStatus) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _mask(token: str) -> str:
    return f"{token[:4]}…(len={len(token)})"


def parse_payload(text: str) -> str:
    """解析请求体，返回 token；格式不对抛 PayloadError。"""
    try:
        payload = json.loads(text)
    except ValueError as err:
        raise PayloadError("invalid_payload", HTTPStatus.BAD_REQUEST) from err
    if not isinstance(payload, dict):
        raise PayloadError("invalid_payload", HTTPStatus.BAD_REQUEST)
    token = payload.get(CONF_TOKEN)
    if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
        raise PayloadError("invalid_payload", HTTPStatus.BAD_REQUEST)
    return token


def _error(code: str, status: HTTPStatus) -> web.Response:
    return web.json_response({"ok": False, "error": code}, status=status)


async def async_handle_webhook(
    hass: HomeAssistant, webhook_id: str, request: web.Request
) -> web.Response:
    """处理一次 token 推送。"""
    entry = next(
        (
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.data.get(CONF_WEBHOOK_ID) == webhook_id
        ),
        None,
    )
    coordinator = getattr(entry, "runtime_data", None) if entry else None
    if coordinator is None:
        return _error("not_ready", HTTPStatus.SERVICE_UNAVAILABLE)

    content_length = getattr(request, "content_length", None)
    if content_length is not None and content_length > WEBHOOK_MAX_BODY:
        return _error("payload_too_large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
    try:
        text = await request.text()
    except UnicodeDecodeError:
        return _error("invalid_payload", HTTPStatus.BAD_REQUEST)
    if len(text.encode("utf-8")) > WEBHOOK_MAX_BODY:
        return _error("payload_too_large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
    try:
        token = parse_payload(text)
    except PayloadError as err:
        _LOGGER.warning("收到格式不合法的 token 推送，已拒绝")
        return _error(err.code, err.status)

    async with coordinator.credential_lock:
        if token == entry.data.get(CONF_TOKEN) and not coordinator.auth_expired:
            return web.json_response({"ok": True, "result": "unchanged"})
        try:
            users = await async_login_and_list(token)
        except TainengAuthError:
            _LOGGER.warning("推送的 token %s 被上游拒绝，未写入", _mask(token))
            return _error("invalid_auth", HTTPStatus.UNAUTHORIZED)
        except (TainengApiError, TimeoutError) as err:
            _LOGGER.warning("校验推送的 token 时无法连接上游: %s", err)
            return _error("cannot_connect", HTTPStatus.BAD_GATEWAY)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("校验推送的 token 时发生未知错误")
            return _error("unknown", HTTPStatus.INTERNAL_SERVER_ERROR)
        if not users:
            return _error("no_users", HTTPStatus.BAD_REQUEST)

        try:
            result, refreshed = await coordinator.async_apply_credential(token)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("应用新 token 时发生未知错误")
            return _error("unknown", HTTPStatus.INTERNAL_SERVER_ERROR)

    _LOGGER.info("已通过 webhook 更新 token %s（%s）", _mask(token), result)
    body: dict[str, object] = {"ok": True, "result": result}
    if result == "updated":
        body["refreshed"] = refreshed
    return web.json_response(body)
