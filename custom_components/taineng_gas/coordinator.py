"""DataUpdateCoordinator for 泰能天然气."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    BindUser,
    MeterData,
    TainengApiClient,
    TainengApiError,
    TainengAuthError,
    new_session,
)
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


@dataclass
class TainengEntryData:
    """每块表的聚合数据。"""

    user: BindUser
    meter: MeterData


class TainengCoordinator(DataUpdateCoordinator[dict[str, TainengEntryData]]):
    """登录并定时拉取所有绑定表的数据。"""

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

    async def async_shutdown(self) -> None:
        """关闭协调器时释放会话。"""
        await super().async_shutdown()
        await self._session.close()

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
            return data
        except TainengAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TainengApiError as err:
            raise UpdateFailed(str(err)) from err

    @property
    def users(self) -> list[BindUser]:
        return self._users or []
