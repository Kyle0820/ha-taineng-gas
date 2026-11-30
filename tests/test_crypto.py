"""AES 加解密单元测试。

不依赖 Home Assistant，仅测试 crypto 模块。
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
from pathlib import Path

_PKG_DIR = (
    Path(__file__).resolve().parent.parent / "custom_components" / "taineng_gas"
)

# 构造一个仅含 const + crypto 的轻量包命名空间，避免触发包 __init__
# 对 homeassistant 的导入（测试环境无需安装 HA）。
_pkg = types.ModuleType("_tn_pkg")
_pkg.__path__ = [str(_PKG_DIR)]
sys.modules["_tn_pkg"] = _pkg


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"_tn_pkg.{name}", _PKG_DIR / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"_tn_pkg.{name}"] = module
    spec.loader.exec_module(module)
    return module


_load("const")
crypto = _load("crypto")

PRIMARY = b"be7b2b01889ecde9"
SECONDARY = b"6c326d5f307fb38e"


def test_roundtrip_primary() -> None:
    plaintext = json.dumps({"userNo": "123", "hello": "世界"})
    cipher = crypto.encrypt(plaintext, PRIMARY)
    assert crypto.decrypt(cipher, PRIMARY) == plaintext


def test_roundtrip_secondary() -> None:
    plaintext = json.dumps({"param": "值", "n": 1})
    cipher = crypto.encrypt(plaintext, SECONDARY)
    assert crypto.decrypt(cipher, SECONDARY) == plaintext


def test_decrypt_any_tries_both_keys() -> None:
    plaintext = "依次尝试两把密钥"
    for key in (PRIMARY, SECONDARY):
        cipher = crypto.encrypt(plaintext, key)
        assert crypto.decrypt_any(cipher) == plaintext


def test_decrypt_any_strips_quotes() -> None:
    plaintext = '{"ok":true}'
    cipher = crypto.encrypt(plaintext, PRIMARY)
    assert crypto.decrypt_any(f'"{cipher}"') == plaintext


def test_decrypt_har_sample() -> None:
    """解出一条来自 HAR 的不含隐私的样例密文（tenantAndChannel 配置响应）。"""
    fixture = Path(__file__).resolve().parent / "fixture_cipher.txt"
    cipher = fixture.read_text().strip()
    decoded = crypto.decrypt_any(cipher)
    payload = json.loads(decoded)
    assert payload["responseCode"] == "100000"
    # 该密文为平台配置响应，确认不含姓名/手机号等个人隐私
    assert not re.search(r"1[3-9]\d{9}", decoded)  # 手机号
    assert not re.search(r"\d{17}[\dXx]", decoded)  # 身份证
