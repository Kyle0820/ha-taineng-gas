"""协调器与 entry 生命周期测试：token 过期保留数值、重启恢复、迁移、选项。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState  # noqa: E402
from homeassistant.const import STATE_UNAVAILABLE  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402

from ha_harness import (  # noqa: E402
    DOMAIN,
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


def _reauth_flows(hass):
    return [
        f
        for f in hass.config_entries.flow.async_progress()
        if f["context"].get("source") == SOURCE_REAUTH
    ]


def test_auth_failure_keeps_values(tmp_path: Path) -> None:
    async def run() -> None:
        hass = await start_hass(tmp_path)
        fake = FakeUpstream()
        with patched_upstream(fake):
            entry = make_entry()
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()
            assert entry.state is ConfigEntryState.LOADED
            assert sensor_state(hass, "account_balance") == "100.0"

            fake.auth_error = True
            coordinator = entry.runtime_data
            await coordinator.async_refresh()
            await hass.async_block_till_done()

            assert coordinator.auth_expired is True
            assert coordinator.last_update_success is True
            assert sensor_state(hass, "account_balance") == "100.0"
            assert sensor_state(hass, "meter_reading") == "123.4"
            assert sensor_state(hass, "account_balance") != STATE_UNAVAILABLE
            assert _reauth_flows(hass) == []

            # 再次失败仍保留，恢复后数值正常更新。
            await coordinator.async_refresh()
            assert sensor_state(hass, "account_balance") == "100.0"
            fake.auth_error = False
            fake.balance = 80.0
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            assert coordinator.auth_expired is False
            assert sensor_state(hass, "account_balance") == "80.0"
            await stop_hass(hass)

    asyncio.run(run())


def test_restart_with_expired_token_restores_cache(tmp_path: Path) -> None:
    async def run() -> None:
        fake = FakeUpstream()
        with patched_upstream(fake):
            hass = await start_hass(tmp_path)
            entry = make_entry()
            entry_id = entry.entry_id
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()
            assert sensor_state(hass, "account_balance") == "100.0"
            await stop_hass(hass)

            fake.auth_error = True
            hass = await start_hass(tmp_path)
            entry = hass.config_entries.async_get_entry(entry_id)
            assert entry is not None
            await hass.config_entries.async_setup(entry_id)
            await hass.async_block_till_done()

            assert entry.state is ConfigEntryState.LOADED
            assert entry.runtime_data.auth_expired is True
            assert sensor_state(hass, "account_balance") == "100.0"
            assert sensor_state(hass, "residual_quantity") == "50.0"
            assert _reauth_flows(hass) == []
            await stop_hass(hass)

    asyncio.run(run())


def test_expired_without_cache_starts_reauth(tmp_path: Path) -> None:
    async def run() -> None:
        hass = await start_hass(tmp_path)
        fake = FakeUpstream()
        fake.auth_error = True
        with patched_upstream(fake):
            entry = make_entry()
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()

            assert entry.state is ConfigEntryState.LOADED
            assert sensor_entity_id(hass, "account_balance") is None
            assert len(_reauth_flows(hass)) == 1
            assert WEBHOOK_ID in hass.data["webhook"]
            await stop_hass(hass)

    asyncio.run(run())


def test_migration_adds_webhook_id(tmp_path: Path) -> None:
    async def run() -> None:
        hass = await start_hass(tmp_path)
        with patched_upstream(FakeUpstream()):
            entry = make_entry(data={"token": TOKEN}, minor_version=1)
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()

            assert entry.state is ConfigEntryState.LOADED
            assert entry.minor_version == 2
            webhook_id = entry.data["webhook_id"]
            assert re.fullmatch(r"[0-9a-f]{64}", webhook_id)
            assert entry.data["token"] == TOKEN
            assert webhook_id in hass.data["webhook"]
            await stop_hass(hass)

    asyncio.run(run())


def test_options_show_webhook_and_toggle_local_only(tmp_path: Path) -> None:
    async def run() -> None:
        hass = await start_hass(tmp_path)
        with patched_upstream(FakeUpstream()):
            entry = make_entry()
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()
            assert hass.data["webhook"][WEBHOOK_ID]["local_only"] is False

            result = await hass.config_entries.options.async_init(entry.entry_id)
            assert result["type"] is FlowResultType.FORM
            placeholders = result["description_placeholders"]
            assert placeholders["webhook_id"] == WEBHOOK_ID
            assert placeholders["webhook_url"].endswith(f"/api/webhook/{WEBHOOK_ID}")

            old = entry.runtime_data
            result = await hass.config_entries.options.async_configure(
                result["flow_id"],
                {"scan_interval_hours": 2, "webhook_local_only": True},
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY
            await hass.async_block_till_done()
            assert entry.runtime_data is not old
            assert hass.data["webhook"][WEBHOOK_ID]["local_only"] is True
            await stop_hass(hass)

    asyncio.run(run())


def test_token_write_does_not_reload(tmp_path: Path) -> None:
    async def run() -> None:
        hass = await start_hass(tmp_path)
        with patched_upstream(FakeUpstream()):
            entry = make_entry()
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()
            old = entry.runtime_data
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, "token": NEW_TOKEN}
            )
            await hass.async_block_till_done()
            assert entry.runtime_data is old
            assert entry.domain == DOMAIN
            await stop_hass(hass)

    asyncio.run(run())
