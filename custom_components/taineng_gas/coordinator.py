"""DataUpdateCoordinator for 泰能天然气."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    BindUser,
    MeterData,
    TainengApiClient,
    TainengApiError,
    TainengAuthError,
    new_session,
)
from .const import CONF_TOKEN, DOMAIN, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


@dataclass
class TainengEntryData:
    """每块表的聚合数据。"""

    user: BindUser
    meter: MeterData


def _build(cls: type, raw: Any) -> Any:
    """按 dataclass 字段过滤未知键后构造。"""
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in raw.items() if k in names})


def _serialize(data: dict[str, TainengEntryData]) -> dict[str, Any]:
    return {
        meter_no: {"user": asdict(item.user), "meter": asdict(item.meter)}
        for meter_no, item in data.items()
    }


def _deserialize(raw: Any) -> dict[str, TainengEntryData]:
    try:
        return {
            meter_no: TainengEntryData(
                user=_build(BindUser, item["user"]),
                meter=_build(MeterData, item["meter"]),
            )
            for meter_no, item in raw.items()
        }
    except (TypeError, ValueError, AttributeError, KeyError) as err:
        _LOGGER.debug("缓存数据无法解析，已忽略: %s", err)
        return {}


class TainengCoordinator(DataUpdateCoordinator[dict[str, TainengEntryData]]):
    """登录并定时拉取所有绑定表的数据。

    token 过期时不让实体变为不可用：返回上次成功的数据（运行中的或本地缓存的）。
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        token: str,
        update_interval: timedelta,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=update_interval,
            config_entry=entry,
        )
        self._token = token
        self._session = new_session()
        self._client = TainengApiClient(self._session, token)
        self._users: list[BindUser] | None = None
        self.auth_expired = False
        self.credential_lock = asyncio.Lock()
        self.webhook_local_only = False
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._cached: dict[str, TainengEntryData] = {}

    async def async_shutdown(self) -> None:
        """关闭协调器时释放会话。"""
        await super().async_shutdown()
        await self._session.close()

    async def async_load_cache(self) -> None:
        """读取上次成功取到的数据，供 token 过期时保留数值。"""
        raw = await self._store.async_load()
        self._cached = _deserialize((raw or {}).get("data", {}))

    async def _async_update_data(self) -> dict[str, TainengEntryData]:
        try:
            # 每轮重新登录以刷新 SESSION 会话。
            await self._client.async_login()
            users = await self._client.async_get_bind_users()
            if not users:
                raise UpdateFailed("未查询到绑定户")
            self._users = users
            now = datetime.now()
            start_time = (now - timedelta(days=365)).strftime("%Y%m%d000000")
            end_time = now.strftime("%Y%m%d235959")
            data: dict[str, TainengEntryData] = {}
            for user in users:
                meter = await self._client.async_fetch_meter_data(
                    user, start_time, end_time
                )
                data[user.meter_no] = TainengEntryData(user=user, meter=meter)
        except TainengAuthError as err:
            return self._handle_auth_failure(err)
        except TainengApiError as err:
            raise UpdateFailed(str(err)) from err

        self.auth_expired = False
        self._cached = data
        await self._store.async_save({"data": _serialize(data)})
        return data

    def _handle_auth_failure(
        self, err: TainengAuthError
    ) -> dict[str, TainengEntryData]:
        if self.auth_expired:
            _LOGGER.debug("token 仍处于过期状态: %s", err)
        else:
            _LOGGER.warning(
                "token 已过期，传感器保留上次数值，等待推送新 token（%s）", err
            )
        self.auth_expired = True
        cached = self.data or self._cached
        if cached:
            return cached
        # 没有任何历史数据可保留：发起 reauth 作为手动兜底。
        self.config_entry.async_start_reauth(self.hass)
        return {}

    async def async_apply_credential(self, token: str) -> tuple[str, bool]:
        """写入已校验的新 token 并立即刷新。

        返回 ("updated", 刷新是否成功) 或 ("reloading", False)。
        """
        hass = self.hass
        entry = self.config_entry
        had_data = bool(self.data)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOKEN: token}
        )
        for flow in entry.async_get_active_flows(hass, {SOURCE_REAUTH}):
            hass.config_entries.flow.async_abort(flow["flow_id"])
        if not had_data:
            # 之前没有实体：重载 entry，用新 token 首次取数并创建实体。
            hass.config_entries.async_schedule_reload(entry.entry_id)
            return "reloading", False
        self._token = token
        self._client.set_token(token)
        await self.async_refresh()
        return "updated", self.last_update_success and not self.auth_expired

    @property
    def users(self) -> list[BindUser]:
        return self._users or []
