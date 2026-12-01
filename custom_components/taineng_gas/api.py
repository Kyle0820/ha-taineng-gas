"""泰能天然气 (eslink 云自助平台) 异步 API 客户端。

鉴权链路（已通过抓包验证）：
1. 微信 OAuth 回调最终 302 到
   http://cloudselfhelp-mobile.eslink.cc/#/index?token=<TOKEN>&opid=<OPID>
2. POST /cloudselfhelp/login，form body token=<TOKEN>，返回 responseCode==100000 即成功，
   服务端通过 Set-Cookie 下发 SESSION，后续请求复用该会话。
3. 业务接口请求/响应用 AES-128-ECB 加密（见 crypto 模块）。
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from .const import (
    AES_KEY_PRIMARY,
    AES_KEY_SECONDARY,
    HOST_MOBILE,
    HOST_UTILITY,
    REQUEST_TIMEOUT,
    RESPONSE_CODE_SUCCESS,
)
from .crypto import decrypt_any, encrypt

_LOGGER = logging.getLogger(__name__)


class TainengApiError(Exception):
    """接口调用失败（网络或业务错误）。"""


class TainengAuthError(TainengApiError):
    """token 失效或鉴权失败，需要重新认证。"""


def _user_agent() -> str:
    return (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 "
        "MicroMessenger/8.0.47 NetType/WIFI Language/zh_CN"
    )


@dataclass
class BindUser:
    """一个绑定户（对应一块表）。"""

    user_no: str
    """用户号（8 位数字），业务接口主键。"""
    meter_no: str
    """表号（12 位数字）。"""
    channel_user_bind_id: int
    """绑定关系 id，queryMeterInfo 需要。"""
    user_name: str
    user_address: str
    org_name: str
    price_all: str = ""
    """阶梯单价，如 "3.540,4.120,4.990"。"""


@dataclass
class MeterData:
    """一块表的实时数据与账单。"""

    account_balance: float | None = None
    meter_balance_amt: float | None = None
    current_month_qty: float | None = None
    meter_reading: float | None = None
    meter_reading_date: str | None = None
    current_cell_voltage: float | None = None
    residual_quantity: float | None = None
    price1: float | None = None
    price_all: str = ""
    ladder: str | None = None
    bills: list[dict[str, Any]] = field(default_factory=list)


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class TainengApiClient:
    """泰能天然气 API 客户端。"""

    def __init__(self, session: aiohttp.ClientSession, token: str) -> None:
        # session 需拥有独立的 cookie jar（unsafe=True），用于保存登录 SESSION。
        self._session = session
        self._token = token
        self._logged_in = False

    @property
    def token(self) -> str:
        return self._token

    def set_token(self, token: str) -> None:
        """替换 token，并丢弃旧 SESSION，让下次登录只依赖新 token。"""
        self._token = token
        self._logged_in = False
        self._session.cookie_jar.clear()

    def _headers(self, host: str, *, form: bool = False) -> dict[str, str]:
        content_type = (
            "application/x-www-form-urlencoded"
            if form
            else "application/json;charset=UTF-8"
        )
        return {
            "token": self._token,
            "X-Requested-With": "XMLHttpRequest",
            "Content-Type": content_type,
            "Origin": host,
            "Referer": f"{host}/",
            "User-Agent": _user_agent(),
        }

    async def _post(
        self,
        host: str,
        path: str,
        *,
        data: str,
        form: bool = False,
    ) -> str:
        url = f"{host}{path}"
        try:
            async with self._session.post(
                url,
                data=data.encode("utf-8"),
                headers=self._headers(host, form=form),
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                resp.raise_for_status()
                return await resp.text()
        except aiohttp.ClientError as err:
            raise TainengApiError(f"请求 {path} 失败: {err}") from err

    async def async_login(self) -> None:
        """用 token 登录，建立 SESSION 会话。"""
        text = await self._post(
            HOST_MOBILE,
            "/cloudselfhelp/login",
            data=f"token={self._token}",
            form=True,
        )
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as err:
            raise TainengApiError(f"登录响应解析失败: {text[:200]}") from err
        if payload.get("responseCode") != RESPONSE_CODE_SUCCESS:
            raise TainengAuthError(
                f"登录失败，token 可能已失效: {payload.get('message')}"
            )
        self._logged_in = True

    async def _call_primary(self, host: str, path: str, payload: dict) -> dict:
        """主密钥接口：请求体是 Base64 密文的 JSON 字符串，响应同样是密文字符串。"""
        body = json.dumps(encrypt(json.dumps(payload), AES_KEY_PRIMARY))
        text = await self._post(host, path, data=body)
        return self._parse_quoted_cipher(text, path)

    async def _call_secondary(self, host: str, path: str, payload: dict) -> dict:
        """备用密钥接口：请求 {"param":<密文>}，响应 {"result":<密文>}。"""
        cipher = encrypt(json.dumps(payload), AES_KEY_SECONDARY)
        body = json.dumps({"param": cipher})
        text = await self._post(host, path, data=body)
        return self._parse_result_cipher(text, path)

    def _parse_quoted_cipher(self, text: str, path: str) -> dict:
        try:
            outer = json.loads(text)
        except json.JSONDecodeError as err:
            raise TainengApiError(f"{path} 响应解析失败: {text[:200]}") from err
        if isinstance(outer, dict) and outer.get("responseCode") == "900000":
            raise TainengAuthError("会话失效，token 可能已过期")
        cipher = outer if isinstance(outer, str) else text
        decoded = decrypt_any(cipher)
        return self._check(json.loads(decoded), path)

    def _parse_result_cipher(self, text: str, path: str) -> dict:
        try:
            outer = json.loads(text)
        except json.JSONDecodeError as err:
            raise TainengApiError(f"{path} 响应解析失败: {text[:200]}") from err
        if outer.get("responseCode") == "900000":
            raise TainengAuthError("会话失效，token 可能已过期")
        result = outer.get("result")
        if not isinstance(result, str):
            raise TainengApiError(f"{path} 响应缺少 result 密文: {text[:200]}")
        decoded = decrypt_any(result)
        return self._check(json.loads(decoded), path)

    @staticmethod
    def _check(payload: dict, path: str) -> dict:
        code = payload.get("responseCode")
        if code == "900000":
            raise TainengAuthError("会话失效，token 可能已过期")
        if code not in (RESPONSE_CODE_SUCCESS, None):
            raise TainengApiError(f"{path} 返回错误 {code}: {payload.get('message')}")
        return payload

    async def async_get_bind_users(self) -> list[BindUser]:
        """获取绑定户列表（getBindUserInfo，主密钥）。"""
        payload = await self._call_primary(
            HOST_MOBILE,
            "/utility/en/userBind/getBindUserInfo",
            {"token": ""},
        )
        result = payload.get("result") or {}
        bind_list = result.get("userBindList") or []
        users: list[BindUser] = []
        for item in bind_list:
            meter_ids = item.get("meterIds") or []
            price_all = meter_ids[0].get("priceall", "") if meter_ids else ""
            users.append(
                BindUser(
                    user_no=str(item.get("userNo") or item.get("useridbak") or ""),
                    meter_no=str(item.get("meterNo") or item.get("userId") or ""),
                    channel_user_bind_id=int(item.get("id") or 0),
                    user_name=item.get("userName") or "",
                    user_address=item.get("userAddress") or "",
                    org_name=item.get("orgName") or "",
                    price_all=price_all,
                )
            )
        return users

    async def async_query_meter_info(self, user: BindUser) -> dict:
        """查询表实时数据（queryMeterInfo，主密钥）。"""
        return await self._call_primary(
            HOST_MOBILE,
            "/utility/en/rechargePayment/queryMeterInfo",
            {
                "userNo": user.user_no,
                "channelUserBindId": user.channel_user_bind_id,
            },
        )

    async def async_query_bills(
        self, user: BindUser, start_time: str, end_time: str
    ) -> list[dict]:
        """查询账单（billQueryAndIotPAYQUERY，备用密钥）。"""
        payload = await self._call_secondary(
            HOST_UTILITY,
            "/utility/en/personalCenter/billQueryAndIotPAYQUERY",
            {
                "userNo": user.user_no,
                "startTime": start_time,
                "endTime": end_time,
                "token": "",
            },
        )
        result = payload.get("result")
        return result if isinstance(result, list) else []

    async def async_fetch_meter_data(
        self, user: BindUser, start_time: str, end_time: str
    ) -> MeterData:
        """组合查询一块表的实时数据与账单。"""
        info = await self.async_query_meter_info(user)
        result = info.get("result") or {}
        meters = result.get("meterInfoList") or []
        data = MeterData(account_balance=_to_float(result.get("accountBalance")))
        data.price_all = user.price_all
        if meters:
            meter = meters[0]
            extend = meter.get("extend") or {}
            data.meter_balance_amt = _to_float(meter.get("meterBalanceAmt"))
            data.current_month_qty = _to_float(meter.get("currentMonthQty"))
            data.meter_reading = _to_float(meter.get("meterReading"))
            data.meter_reading_date = meter.get("meterReadingDate")
            data.current_cell_voltage = _to_float(meter.get("currentCellVoltage"))
            data.residual_quantity = _to_float(extend.get("residualQuantity1"))
            data.price1 = _to_float(extend.get("price1"))
            data.ladder = extend.get("ladder")
            if extend.get("priceall"):
                data.price_all = extend["priceall"]

        try:
            data.bills = await self.async_query_bills(user, start_time, end_time)
        except TainengApiError as err:
            _LOGGER.warning("查询账单失败（用户 %s）: %s", user.user_no, err)
        return data

    async def async_validate(self) -> list[BindUser]:
        """登录并返回绑定户列表，用于 config flow 校验。"""
        await self.async_login()
        return await self.async_get_bind_users()


def new_session() -> aiohttp.ClientSession:
    """创建带独立 cookie jar 的会话（HTTP 接口需 unsafe=True）。"""
    return aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))


async def async_login_and_list(token: str) -> list[BindUser]:
    """便捷函数：用 token 登录并返回绑定户列表（config flow 校验用）。"""
    session = new_session()
    try:
        client = TainengApiClient(session, token)
        async with asyncio.timeout(REQUEST_TIMEOUT * 3):
            return await client.async_validate()
    finally:
        await session.close()
