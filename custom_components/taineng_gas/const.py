"""Constants for the 泰能天然气 (Taineng Gas) integration."""

from __future__ import annotations

import re
from datetime import timedelta

DOMAIN = "taineng_gas"

# 配置项键名
CONF_TOKEN = "token"
CONF_SCAN_INTERVAL_HOURS = "scan_interval_hours"
CONF_WEBHOOK_LOCAL_ONLY = "webhook_local_only"

# 默认更新间隔（小时），可在选项中配置
DEFAULT_SCAN_INTERVAL_HOURS = 2
MIN_SCAN_INTERVAL_HOURS = 1
MAX_SCAN_INTERVAL_HOURS = 24

# 接口主机
HOST_MOBILE = "http://cloudselfhelp-mobile.eslink.cc"
HOST_UTILITY = "http://utilityserve-mobilenew.eslink.cc"

# AES 密钥（JS 中硬编码）：主密钥 / 备用密钥
AES_KEY_PRIMARY = b"be7b2b01889ecde9"
AES_KEY_SECONDARY = b"6c326d5f307fb38e"

# 接口成功标志
RESPONSE_CODE_SUCCESS = "100000"

# 请求超时（秒）
REQUEST_TIMEOUT = 30

MANUFACTURER = "泰能天然气有限公司"

DEFAULT_UPDATE_INTERVAL = timedelta(hours=DEFAULT_SCAN_INTERVAL_HOURS)

# webhook 接收新 token：默认允许外网推送；请求体上限（字节）与 token 格式
DEFAULT_WEBHOOK_LOCAL_ONLY = False
WEBHOOK_MAX_BODY = 1024
TOKEN_PATTERN = re.compile(r"[0-9a-fA-F]{32}")

# 协调器数据缓存（.storage/taineng_gas.<entry_id>）版本
STORAGE_VERSION = 1
