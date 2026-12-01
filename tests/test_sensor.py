"""传感器取值规则测试：最近账单月份。

需要安装 Home Assistant（sensor 模块依赖 HA），未安装时跳过。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.taineng_gas.api import BindUser, MeterData  # noqa: E402
from custom_components.taineng_gas.coordinator import TainengEntryData  # noqa: E402
from custom_components.taineng_gas.sensor import (  # noqa: E402
    _latest_bill_month,
    _latest_bill_month_attrs,
)


def _charge(pay_date: str, bill_date: str | None) -> dict:
    return {
        "payDate": pay_date,
        "feeDetailList": [{"billDate": bill_date, "shouldFee": "1", "feeQuantity": "1"}],
    }


def _data(*bills: dict) -> TainengEntryData:
    user = BindUser(
        user_no="1",
        meter_no="1",
        channel_user_bind_id=1,
        user_name="",
        user_address="",
        org_name="",
    )
    return TainengEntryData(user=user, meter=MeterData(bills=list(bills)))


def test_month_is_before_bill_date():
    data = _data(
        _charge("20261101135238", "2026-11-01 04:19"),
        _charge("20261201145118", "2026-12-01 04:21"),
        {"payDate": "20261215000000", "payMoney": "50", "feeDetailList": []},
    )
    assert _latest_bill_month(data) == "2026-11"
    assert _latest_bill_month_attrs(data) == {
        "账单日期": "2026-12-01 04:21",
        "扣费日期": "20261201145118",
    }


def test_january_bill_belongs_to_previous_year():
    assert _latest_bill_month(_data(_charge("20260102100526", "2026-01-01 04:38"))) == "2025-12"


def test_mid_month_bill_stays_in_same_month():
    assert _latest_bill_month(_data(_charge("20261215090000", "2026-12-15 09:00"))) == "2026-12"


def test_falls_back_to_pay_date():
    assert _latest_bill_month(_data(_charge("20261001140236", None))) == "2026-09"


@pytest.mark.parametrize("bill_date", ["", "bad", "2026-13-01"])
def test_invalid_date_returns_none(bill_date):
    assert _latest_bill_month(_data(_charge("", bill_date))) is None


def test_no_charge_records():
    data = _data({"payDate": "20261215000000", "payMoney": "50", "feeDetailList": []})
    assert _latest_bill_month(data) is None
    assert _latest_bill_month_attrs(data) == {"账单日期": None, "扣费日期": None}
