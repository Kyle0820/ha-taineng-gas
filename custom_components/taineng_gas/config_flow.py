"""Config flow for 泰能天然气."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import callback
from homeassistant.helpers.network import NoURLAvailableError

from .api import TainengApiError, TainengAuthError, async_login_and_list
from .const import (
    CONF_SCAN_INTERVAL_HOURS,
    CONF_TOKEN,
    CONF_WEBHOOK_LOCAL_ONLY,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DEFAULT_WEBHOOK_LOCAL_ONLY,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema({vol.Required(CONF_TOKEN): str})


async def _validate_token(token: str) -> tuple[str, str | None]:
    """校验 token，成功返回 (标题, None)，失败返回 ("", 错误码)。"""
    token = token.strip()
    if not token:
        return "", "invalid_token"
    try:
        users = await async_login_and_list(token)
    except TainengAuthError:
        return "", "invalid_auth"
    except TainengApiError:
        return "", "cannot_connect"
    except Exception:  # noqa: BLE001
        _LOGGER.exception("校验 token 时发生未知错误")
        return "", "unknown"
    if not users:
        return "", "no_users"
    title = users[0].org_name or "泰能天然气"
    return title, None


class TainengConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for 泰能天然气."""

    VERSION = 1
    MINOR_VERSION = 2

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            title, error = await _validate_token(token)
            if error is None:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_TOKEN: token,
                        CONF_WEBHOOK_ID: webhook.async_generate_id(),
                    },
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            _, error = await _validate_token(token)
            if error is None:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(),
                    data_updates={CONF_TOKEN: token},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> TainengOptionsFlow:
        return TainengOptionsFlow()


class TainengOptionsFlow(OptionsFlow):
    """管理更新间隔与 webhook 推送设置，并显示 webhook ID/地址。"""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        current = options.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS)
        local_only = options.get(CONF_WEBHOOK_LOCAL_ONLY, DEFAULT_WEBHOOK_LOCAL_ONLY)
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL_HOURS, default=current
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(
                        min=MIN_SCAN_INTERVAL_HOURS, max=MAX_SCAN_INTERVAL_HOURS
                    ),
                ),
                vol.Required(CONF_WEBHOOK_LOCAL_ONLY, default=local_only): bool,
            }
        )
        webhook_id = self.config_entry.data.get(CONF_WEBHOOK_ID, "")
        try:
            webhook_url = webhook.async_generate_url(self.hass, webhook_id)
        except NoURLAvailableError:
            webhook_url = "http://<HA地址>:8123" + webhook.async_generate_path(
                webhook_id
            )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={
                "webhook_id": webhook_id,
                "webhook_url": webhook_url,
            },
        )
