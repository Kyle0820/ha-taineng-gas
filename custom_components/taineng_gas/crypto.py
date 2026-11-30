"""AES-128-ECB + PKCS7 加解密工具。

eslink 云自助平台的业务接口使用 AES-128-ECB + PKCS7 padding，密文经 Base64 编码。
JS 中硬编码两把密钥，解密时依次尝试。
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

from .const import AES_KEY_PRIMARY, AES_KEY_SECONDARY

_BLOCK_BITS = 128
_KEYS = (AES_KEY_PRIMARY, AES_KEY_SECONDARY)


def encrypt(plaintext: str, key: bytes) -> str:
    """用指定密钥 AES-128-ECB 加密明文，返回 Base64 密文。"""
    padder = PKCS7(_BLOCK_BITS).padder()
    padded = padder.update(plaintext.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.ECB())  # noqa: S305 - 服务端要求
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ciphertext).decode("ascii")


def decrypt(ciphertext_b64: str, key: bytes) -> str:
    """用指定密钥解密一段 Base64 密文，失败抛出异常。"""
    raw = base64.b64decode(ciphertext_b64)
    cipher = Cipher(algorithms.AES(key), modes.ECB())  # noqa: S305 - 服务端要求
    decryptor = cipher.decryptor()
    padded = decryptor.update(raw) + decryptor.finalize()
    unpadder = PKCS7(_BLOCK_BITS).unpadder()
    data = unpadder.update(padded) + unpadder.finalize()
    return data.decode("utf-8")


def decrypt_any(ciphertext_b64: str) -> str:
    """依次尝试两把密钥解密，返回第一个成功的明文。

    部分接口响应体是带双引号的 JSON 字符串，这里先去掉首尾引号与空白。
    """
    text = ciphertext_b64.strip().strip('"')
    last_error: Exception | None = None
    for key in _KEYS:
        try:
            return decrypt(text, key)
        except Exception as err:  # noqa: BLE001 - 换下一把密钥重试
            last_error = err
    raise ValueError("无法用任一密钥解密密文") from last_error
