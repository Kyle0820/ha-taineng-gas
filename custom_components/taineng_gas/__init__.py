"""The 泰能天然气 (Taineng Gas) integration."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import (
    CONF_SCAN_INTERVAL_HOURS,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
)
from .coordinator import TainengCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]

type TainengConfigEntry = ConfigEntry[TainengCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TainengConfigEntry) -> bool:
    """Set up 泰能天然气 from a config entry."""
    token = entry.data[CONF_TOKEN]
    hours = entry.options.get(
        CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS
    )
    coordinator = TainengCoordinator(
        hass, entry, token, timedelta(hours=hours)
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TainengConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_shutdown()
    return unload_ok


async def _async_update_listener(
    hass: HomeAssistant, entry: TainengConfigEntry
) -> None:
    """选项变更后重新加载。"""
    await hass.config_entries.async_reload(entry.entry_id)
