"""内存 Home Assistant 实例，供集成测试使用（不联网、不启动 http）。"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from homeassistant import loader  # noqa: E402
from homeassistant.config_entries import ConfigEntries, ConfigEntry  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import (  # noqa: E402
    area_registry,
    category_registry,
    device_registry,
    entity_registry,
    floor_registry,
    issue_registry,
    label_registry,
)

DOMAIN = "taineng_gas"
TOKEN = "0123456789abcdef0123456789abcdef"
NEW_TOKEN = "fedcba9876543210fedcba9876543210"
WEBHOOK_ID = "ab" * 32


async def start_hass(config_dir: Path) -> HomeAssistant:
    """启动一个只含注册表与 config entries 的 HA 实例。"""
    config_dir.mkdir(parents=True, exist_ok=True)
    hass = HomeAssistant(str(config_dir))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    await area_registry.async_load(hass)
    await floor_registry.async_load(hass)
    await label_registry.async_load(hass)
    await category_registry.async_load(hass)
    await device_registry.async_load(hass)
    await entity_registry.async_load(hass)
    await issue_registry.async_load(hass)
    hass.config_entries = ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    # 跳过 http/webhook 组件的真实加载（http 依赖 hass.auth），webhook.async_register 仍可用。
    hass.config.components.update({"http", "webhook"})
    await hass.async_start()
    return hass


def make_entry(
    *,
    data: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    minor_version: int = 2,
    entry_id: str | None = None,
) -> ConfigEntry:
    if data is None:
        data = {"token": TOKEN, "webhook_id": WEBHOOK_ID}
    return ConfigEntry(
        version=1,
        minor_version=minor_version,
        domain=DOMAIN,
        title="泰能天然气",
        data=data,
        options=options or {},
        source="user",
        unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}),
        entry_id=entry_id,
    )


class FakeUpstream:
    """替代泰能上游接口的假数据（合成值）。"""

    def __init__(self) -> None:
        from custom_components.taineng_gas.api import BindUser

        self.users = [
            BindUser(
                user_no="00000001",
                meter_no="000000000001",
                channel_user_bind_id=1,
                user_name="测试用户",
                user_address="测试地址",
                org_name="泰能天然气",
                price_all="3.000,3.500,4.000",
            )
        ]
        self.balance = 100.0
        self.auth_error = False
        self.login_tokens: list[str] = []

    def meter(self):
        from custom_components.taineng_gas.api import MeterData

        return MeterData(
            account_balance=self.balance,
            meter_balance_amt=10.0,
            current_month_qty=1.5,
            meter_reading=123.4,
            meter_reading_date="2025-01-01",
            residual_quantity=50.0,
            price1=3.0,
            price_all="3.000,3.500,4.000",
            bills=[],
        )


@contextmanager
def patched_upstream(fake: FakeUpstream) -> Iterator[None]:
    """patch 协调器使用的客户端方法，不联网。"""
    from custom_components.taineng_gas.api import TainengApiClient, TainengAuthError

    async def login(self) -> None:
        fake.login_tokens.append(self.token)
        if fake.auth_error:
            raise TainengAuthError("登录失败，token 可能已失效")

    async def bind_users(self):
        return list(fake.users)

    async def fetch(self, user, start_time, end_time):
        return fake.meter()

    with (
        patch.object(TainengApiClient, "async_login", login),
        patch.object(TainengApiClient, "async_get_bind_users", bind_users),
        patch.object(TainengApiClient, "async_fetch_meter_data", fetch),
    ):
        yield


def sensor_entity_id(hass: HomeAssistant, key: str) -> str | None:
    return entity_registry.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"000000000001_{key}"
    )


def sensor_state(hass: HomeAssistant, key: str) -> str | None:
    entity_id = sensor_entity_id(hass, key)
    if entity_id is None:
        return None
    state = hass.states.get(entity_id)
    return state.state if state else None


async def stop_hass(hass: HomeAssistant) -> None:
    for entry in hass.config_entries.async_entries():
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    await hass.async_stop(force=True)
