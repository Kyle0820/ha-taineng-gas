"""Sensor platform for 泰能天然气."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfElectricPotential, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import TainengConfigEntry
from .const import DOMAIN, MANUFACTURER
from .coordinator import TainengCoordinator, TainengEntryData

CURRENCY_CNY = "CNY"


@dataclass(frozen=True, kw_only=True)
class TainengSensorDescription(SensorEntityDescription):
    """泰能传感器描述。"""

    value_fn: Callable[[TainengEntryData], Any]
    attr_fn: Callable[[TainengEntryData], dict[str, Any]] | None = None


def _ladder_prices(data: TainengEntryData) -> dict[str, Any]:
    price_all = data.meter.price_all
    attrs: dict[str, Any] = {"阶梯单价": price_all}
    if price_all:
        parts = [p.strip() for p in price_all.split(",") if p.strip()]
        for idx, value in enumerate(parts, start=1):
            attrs[f"第{idx}阶梯单价"] = value
    return attrs


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sum_details(details: list[dict], key: str) -> float | None:
    values = [_to_float(d.get(key)) for d in details]
    values = [v for v in values if v is not None]
    return round(sum(values), 2) if values else None


def _charge_bills(data: TainengEntryData) -> list[dict]:
    """扣费记录（feeDetailList 非空），按日期从新到旧；充值记录不计入。"""
    charges = [b for b in data.meter.bills if b.get("feeDetailList")]
    return sorted(charges, key=lambda b: str(b.get("payDate") or ""), reverse=True)


def _latest_bill(data: TainengEntryData) -> dict | None:
    charges = _charge_bills(data)
    return charges[0] if charges else None


def _latest_bill_money(data: TainengEntryData) -> float | None:
    bill = _latest_bill(data)
    if not bill:
        return None
    return _sum_details(bill["feeDetailList"], "shouldFee")


def _latest_bill_attrs(data: TainengEntryData) -> dict[str, Any]:
    latest = _latest_bill(data) or {}
    details = latest.get("feeDetailList") or []
    history = []
    for bill in _charge_bills(data):
        items = bill["feeDetailList"]
        first = items[0]
        history.append(
            {
                "账单日期": first.get("billDate") or bill.get("payDate"),
                "扣费日期": bill.get("payDate"),
                "用量": _sum_details(items, "feeQuantity"),
                "费用": _sum_details(items, "shouldFee"),
                "本次读数": items[-1].get("thisNum"),
                "上次读数": first.get("lateNum"),
                "单价": [d.get("unitPrice") for d in items],
            }
        )
    payments = [
        {
            "缴费日期": b.get("payDate"),
            "金额": b.get("payMoney"),
            "方式": (b.get("payMethodDes") or "").strip(),
            "状态": b.get("payStatus"),
        }
        for b in data.meter.bills
        if not b.get("feeDetailList")
    ]
    return {
        "最新账单日期": (details[0].get("billDate") if details else None)
        or latest.get("payDate"),
        "最新用量": _sum_details(details, "feeQuantity") if details else None,
        "逐月明细": history,
        "充值记录": payments,
    }


def _latest_bill_date(data: TainengEntryData) -> str | None:
    """最新扣费记录的账单日期，缺失时用扣费日期。"""
    bill = _latest_bill(data)
    if not bill:
        return None
    details = bill.get("feeDetailList") or []
    return (details[0].get("billDate") if details else None) or bill.get("payDate")


def _parse_date(value: Any) -> date | None:
    """解析 "2026-12-01 04:21" 或 "20261201145118" 的日期部分。"""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(digits) < 8:
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def _latest_bill_month(data: TainengEntryData) -> str | None:
    """最近账单的用气月份。

    每月 1 日结算上个月的用气，账单计到结算日前一天，所以取账单日期前一天所在月。
    """
    bill_date = _parse_date(_latest_bill_date(data))
    if bill_date is None:
        return None
    return (bill_date - timedelta(days=1)).strftime("%Y-%m")


def _latest_bill_month_attrs(data: TainengEntryData) -> dict[str, Any]:
    bill = _latest_bill(data) or {}
    return {
        "账单日期": _latest_bill_date(data),
        "扣费日期": bill.get("payDate"),
    }


SENSORS: tuple[TainengSensorDescription, ...] = (
    TainengSensorDescription(
        key="account_balance",
        translation_key="account_balance",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_CNY,
        value_fn=lambda d: d.meter.account_balance,
    ),
    TainengSensorDescription(
        key="meter_balance",
        translation_key="meter_balance",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_CNY,
        value_fn=lambda d: d.meter.meter_balance_amt,
    ),
    TainengSensorDescription(
        key="current_month_qty",
        translation_key="current_month_qty",
        device_class=SensorDeviceClass.GAS,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: d.meter.current_month_qty,
    ),
    TainengSensorDescription(
        key="meter_reading",
        translation_key="meter_reading",
        device_class=SensorDeviceClass.GAS,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: d.meter.meter_reading,
        attr_fn=lambda d: {"抄表日期": d.meter.meter_reading_date},
    ),
    TainengSensorDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.meter.current_cell_voltage,
    ),
    TainengSensorDescription(
        key="residual_quantity",
        translation_key="residual_quantity",
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.meter.residual_quantity,
    ),
    TainengSensorDescription(
        key="current_price",
        translation_key="current_price",
        native_unit_of_measurement=f"{CURRENCY_CNY}/m³",
        value_fn=lambda d: d.meter.price1,
        attr_fn=_ladder_prices,
    ),
    TainengSensorDescription(
        key="latest_bill",
        translation_key="latest_bill",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_CNY,
        value_fn=_latest_bill_money,
        attr_fn=_latest_bill_attrs,
    ),
    TainengSensorDescription(
        key="latest_bill_month",
        translation_key="latest_bill_month",
        icon="mdi:calendar-month",
        value_fn=_latest_bill_month,
        attr_fn=_latest_bill_month_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TainengConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors."""
    coordinator = entry.runtime_data
    entities: list[TainengSensor] = []
    for meter_no in coordinator.data:
        for description in SENSORS:
            entities.append(TainengSensor(coordinator, meter_no, description))
    async_add_entities(entities)


class TainengSensor(CoordinatorEntity[TainengCoordinator], SensorEntity):
    """一个泰能传感器。"""

    entity_description: TainengSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TainengCoordinator,
        meter_no: str,
        description: TainengSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self._meter_no = meter_no
        self.entity_description = description
        self._attr_unique_id = f"{meter_no}_{description.key}"
        entry = coordinator.data[meter_no]
        name = entry.user.user_name or meter_no
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, meter_no)},
            manufacturer=MANUFACTURER,
            name=f"{name} ({meter_no})",
            model="燃气表",
            configuration_url="http://cloudselfhelp-mobile.eslink.cc",
        )

    @property
    def _entry(self) -> TainengEntryData | None:
        return self.coordinator.data.get(self._meter_no)

    @property
    def available(self) -> bool:
        return super().available and self._entry is not None

    @property
    def native_value(self) -> Any:
        entry = self._entry
        if entry is None:
            return None
        return self.entity_description.value_fn(entry)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        entry = self._entry
        if entry is None or self.entity_description.attr_fn is None:
            return None
        return self.entity_description.attr_fn(entry)
