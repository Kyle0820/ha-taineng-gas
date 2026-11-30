"""Sensor platform for 泰能天然气."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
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
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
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


def _latest_bill(data: TainengEntryData) -> dict | None:
    bills = data.meter.bills
    return bills[0] if bills else None


def _latest_bill_money(data: TainengEntryData) -> float | None:
    bill = _latest_bill(data)
    if not bill:
        return None
    try:
        return float(bill.get("payMoney"))
    except (TypeError, ValueError):
        return None


def _latest_bill_attrs(data: TainengEntryData) -> dict[str, Any]:
    bills = data.meter.bills
    latest = bills[0] if bills else {}
    detail = (latest.get("feeDetailList") or [{}])[0] if latest else {}
    history = []
    for bill in bills:
        d = (bill.get("feeDetailList") or [{}])
        first = d[0] if d else {}
        history.append(
            {
                "缴费日期": bill.get("payDate"),
                "金额": bill.get("payMoney"),
                "方式": (bill.get("payMethodDes") or "").strip(),
                "状态": bill.get("payStatus"),
                "用量": first.get("feeQuantity"),
                "本次读数": first.get("thisNum"),
                "上次读数": first.get("lateNum"),
                "单价": first.get("unitPrice"),
                "费用": first.get("shouldFee"),
            }
        )
    return {
        "最新缴费日期": latest.get("payDate"),
        "最新用量": detail.get("feeQuantity"),
        "缴费方式": (latest.get("payMethodDes") or "").strip(),
        "缴费状态": latest.get("payStatus"),
        "逐月明细": history,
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
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.MEASUREMENT,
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
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TainengConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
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
