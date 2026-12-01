"""The 泰能天然气 (Taineng Gas) integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from functools import partial

from aiohttp.hdrs import METH_POST

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_WEBHOOK_ID, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    CONF_SCAN_INTERVAL_HOURS,
    CONF_TOKEN,
    CONF_WEBHOOK_LOCAL_ONLY,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DEFAULT_WEBHOOK_LOCAL_ONLY,
    DOMAIN,
    STORAGE_VERSION,
)
from .coordinator import TainengCoordinator
from .credential_webhook import async_handle_webhook

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]

type TainengConfigEntry = ConfigEntry[TainengCoordinator]


def _update_interval(entry: ConfigEntry) -> timedelta:
    hours = entry.options.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS)
    return timedelta(hours=hours)


def _local_only(entry: ConfigEntry) -> bool:
    return bool(entry.options.get(CONF_WEBHOOK_LOCAL_ONLY, DEFAULT_WEBHOOK_LOCAL_ONLY))


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 → 1.2：为已有 entry 补上 webhook ID。"""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        data = dict(entry.data)
        data.setdefault(CONF_WEBHOOK_ID, webhook.async_generate_id())
        hass.config_entries.async_update_entry(entry, data=data, minor_version=2)
        _LOGGER.debug("已迁移到 1.2，补充 webhook ID")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TainengConfigEntry) -> bool:
    """Set up 泰能天然气 from a config entry."""
    token = entry.data[CONF_TOKEN]
    coordinator = TainengCoordinator(hass, entry, token, _update_interval(entry))
    await coordinator.async_load_cache()
    coordinator.webhook_local_only = _local_only(entry)
    entry.runtime_data = coordinator

    webhook_id = entry.data[CONF_WEBHOOK_ID]
    webhook.async_register(
        hass,
        DOMAIN,
        "泰能天然气",
        webhook_id,
        async_handle_webhook,
        local_only=coordinator.webhook_local_only,
        allowed_methods=[METH_POST],
    )
    entry.async_on_unload(partial(webhook.async_unregister, hass, webhook_id))

    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TainengConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_shutdown()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """删除集成时一并删除本地数据缓存。"""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()


async def _async_update_listener(
    hass: HomeAssistant, entry: TainengConfigEntry
) -> None:
    """选项（更新间隔、仅局域网推送）变更后重新加载；token 写回不重载。"""
    coordinator = entry.runtime_data
    if (
        _update_interval(entry) != coordinator.update_interval
        or _local_only(entry) != coordinator.webhook_local_only
    ):
        await hass.config_entries.async_reload(entry.entry_id)
