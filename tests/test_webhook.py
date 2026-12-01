"""webhook 接收新 token：格式校验、上游校验、写入 entry 并刷新。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components import webhook  # noqa: E402
from homeassistant.util.aiohttp import MockRequest  # noqa: E402

from ha_harness import (  # noqa: E402
    NEW_TOKEN,
    TOKEN,
    WEBHOOK_ID,
    FakeUpstream,
    make_entry,
    patched_upstream,
    sensor_entity_id,
    sensor_state,
    start_hass,
    stop_hass,
)

from custom_components.taineng_gas import credential_webhook  # noqa: E402
from custom_components.taineng_gas.api import (  # noqa: E402
    TainengApiError,
    TainengAuthError,
)
from custom_components.taineng_gas.credential_webhook import (  # noqa: E402
    PayloadError,
    parse_payload,
)

VALIDATOR = "custom_components.taineng_gas.credential_webhook.async_login_and_list"


# ---------- parse_payload ----------


def test_parse_payload_accepts_valid_token() -> None:
    assert parse_payload(json.dumps({"token": NEW_TOKEN})) == NEW_TOKEN
    upper = NEW_TOKEN.upper()
    assert parse_payload(json.dumps({"token": upper, "extra": 1})) == upper


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "",
        json.dumps([NEW_TOKEN]),
        json.dumps("token"),
        json.dumps({}),
        json.dumps({"cookie": NEW_TOKEN}),
        json.dumps({"token": 123}),
        json.dumps({"token": None}),
        json.dumps({"token": NEW_TOKEN[:31]}),
        json.dumps({"token": NEW_TOKEN + "0"}),
        json.dumps({"token": "g" + NEW_TOKEN[1:]}),
        json.dumps({"token": " " + NEW_TOKEN[1:]}),
        json.dumps({"token": NEW_TOKEN + "\n"}),
        json.dumps({"token": NEW_TOKEN[:16] + " " + NEW_TOKEN[17:]}),
    ],
)
def test_parse_payload_rejects_invalid(text: str) -> None:
    with pytest.raises(PayloadError) as info:
        parse_payload(text)
    assert info.value.code == "invalid_payload"
    assert info.value.status == 400


# ---------- webhook 端到端（内存 HA） ----------


async def _post(hass, body: bytes | str, webhook_id: str = WEBHOOK_ID):
    if isinstance(body, str):
        body = body.encode()
    resp = await webhook.async_handle_webhook(
        hass, webhook_id, MockRequest(content=body, mock_source="test", method="POST")
    )
    payload = json.loads(resp.body) if resp.body else None
    return resp.status, payload


async def _loaded(tmp_path: Path, fake: FakeUpstream):
    hass = await start_hass(tmp_path)
    entry = make_entry()
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    return hass, entry


def _token_body(token: str = NEW_TOKEN) -> str:
    return json.dumps({"token": token})


def test_webhook_updates_token_and_refreshes(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            coordinator = entry.runtime_data
            assert sensor_state(hass, "account_balance") == "100.0"
            fake.balance = 66.0
            validator = AsyncMock(return_value=fake.users)
            with patch(VALIDATOR, validator):
                status, body = await _post(hass, _token_body())
            await hass.async_block_till_done()

            assert status == 200
            assert body == {"ok": True, "result": "updated", "refreshed": True}
            validator.assert_awaited_once_with(NEW_TOKEN)
            assert entry.data["token"] == NEW_TOKEN
            assert entry.data["webhook_id"] == WEBHOOK_ID
            assert coordinator._client.token == NEW_TOKEN
            assert fake.login_tokens[-1] == NEW_TOKEN
            assert entry.runtime_data is coordinator  # 没有重载
            assert sensor_state(hass, "account_balance") == "66.0"
            await stop_hass(hass)

    asyncio.run(run())


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        json.dumps({"token": "x" * 32}),
        json.dumps({"token": NEW_TOKEN[:31]}),
        json.dumps({"cookie": NEW_TOKEN}),
    ],
)
def test_webhook_rejects_invalid_payload(tmp_path: Path, body: str) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            validator = AsyncMock(return_value=fake.users)
            with patch(VALIDATOR, validator):
                status, payload = await _post(hass, body)
            assert status == 400
            assert payload == {"ok": False, "error": "invalid_payload"}
            validator.assert_not_awaited()
            assert entry.data["token"] == TOKEN
            await stop_hass(hass)

    asyncio.run(run())


def test_webhook_rejects_oversized_body(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            body = json.dumps({"token": NEW_TOKEN, "pad": ""})
            body = body[:-2] + "x" * (1025 - len(body)) + '"}'
            assert len(body.encode()) == 1025
            validator = AsyncMock(return_value=fake.users)
            with patch(VALIDATOR, validator):
                status, payload = await _post(hass, body)
            assert status == 413
            assert payload == {"ok": False, "error": "payload_too_large"}
            validator.assert_not_awaited()
            assert entry.data["token"] == TOKEN
            await stop_hass(hass)

    asyncio.run(run())


@pytest.mark.parametrize(
    ("side_effect", "status", "code"),
    [
        (TainengAuthError("登录失败"), 401, "invalid_auth"),
        (TainengApiError("请求失败"), 502, "cannot_connect"),
        (TimeoutError(), 502, "cannot_connect"),
        (RuntimeError("boom"), 500, "unknown"),
    ],
)
def test_webhook_upstream_rejection_keeps_entry(
    tmp_path: Path, side_effect: Exception, status: int, code: str
) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            logins = len(fake.login_tokens)
            with patch(VALIDATOR, AsyncMock(side_effect=side_effect)):
                got_status, payload = await _post(hass, _token_body())
            assert got_status == status
            assert payload == {"ok": False, "error": code}
            assert entry.data["token"] == TOKEN
            assert entry.runtime_data._client.token == TOKEN
            assert len(fake.login_tokens) == logins  # 没有触发刷新
            await stop_hass(hass)

    asyncio.run(run())


def test_webhook_no_users(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            with patch(VALIDATOR, AsyncMock(return_value=[])):
                status, payload = await _post(hass, _token_body())
            assert status == 400
            assert payload == {"ok": False, "error": "no_users"}
            assert entry.data["token"] == TOKEN
            await stop_hass(hass)

    asyncio.run(run())


def test_webhook_same_token_unchanged(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            validator = AsyncMock(return_value=fake.users)
            with patch(VALIDATOR, validator):
                status, payload = await _post(hass, _token_body(TOKEN))
            assert status == 200
            assert payload == {"ok": True, "result": "unchanged"}
            validator.assert_not_awaited()
            await stop_hass(hass)

    asyncio.run(run())


def test_webhook_after_expiry_restores_fresh_values(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            coordinator = entry.runtime_data
            fake.auth_error = True
            await coordinator.async_refresh()
            assert coordinator.auth_expired is True
            assert sensor_state(hass, "account_balance") == "100.0"

            # 同一个 token 在过期状态下推送也会重新校验，而不是 unchanged。
            fake.auth_error = False
            fake.balance = 42.0
            with patch(VALIDATOR, AsyncMock(return_value=fake.users)):
                status, payload = await _post(hass, _token_body())
            await hass.async_block_till_done()
            assert status == 200
            assert payload == {"ok": True, "result": "updated", "refreshed": True}
            assert coordinator.auth_expired is False
            assert entry.data["token"] == NEW_TOKEN
            assert sensor_state(hass, "account_balance") == "42.0"
            await stop_hass(hass)

    asyncio.run(run())


def test_webhook_refresh_failure_reports_not_refreshed(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            # 校验通过，但随后协调器刷新时 token 已失效。
            fake.auth_error = True
            with patch(VALIDATOR, AsyncMock(return_value=fake.users)):
                status, payload = await _post(hass, _token_body())
            assert status == 200
            assert payload == {"ok": True, "result": "updated", "refreshed": False}
            assert entry.data["token"] == NEW_TOKEN
            assert sensor_state(hass, "account_balance") == "100.0"
            await stop_hass(hass)

    asyncio.run(run())


def test_webhook_without_data_reloads_entry(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        fake.auth_error = True
        with patched_upstream(fake):
            hass, entry = await _loaded(tmp_path, fake)
            assert sensor_entity_id(hass, "account_balance") is None
            reauth = [
                f
                for f in hass.config_entries.flow.async_progress()
                if f["context"].get("source") == "reauth"
            ]
            assert len(reauth) == 1

            fake.auth_error = False
            with patch(VALIDATOR, AsyncMock(return_value=fake.users)):
                status, payload = await _post(hass, _token_body())
            assert status == 200
            assert payload == {"ok": True, "result": "reloading"}
            await hass.async_block_till_done()

            assert entry.data["token"] == NEW_TOKEN
            assert sensor_state(hass, "account_balance") == "100.0"
            assert fake.login_tokens[-1] == NEW_TOKEN
            assert not [
                f
                for f in hass.config_entries.flow.async_progress()
                if f["context"].get("source") == "reauth"
            ]
            await stop_hass(hass)

    asyncio.run(run())


def test_handler_unknown_webhook_not_ready(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass, _ = await _loaded(tmp_path, fake)
            resp = await credential_webhook.async_handle_webhook(
                hass,
                "cd" * 32,
                MockRequest(
                    content=_token_body().encode(), mock_source="test", method="POST"
                ),
            )
            assert resp.status == 503
            assert json.loads(resp.body) == {"ok": False, "error": "not_ready"}
            # 未注册的 ID 由 HA 统一返回 200 空 body。
            status, payload = await _post(hass, _token_body(), "cd" * 32)
            assert status == 200 and payload is None
            await stop_hass(hass)

    asyncio.run(run())
