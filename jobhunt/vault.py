"""凭证加密存取.

密钥来自环境变量 ``JH_KEY`` (Fernet base64 key, 由 :func:`generate_key` 生成).
所有凭证以 JSON 序列化后用 Fernet 加密, 存进 SQLite 的 BLOB 字段.
"""

from __future__ import annotations

import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

ENV_KEY = "JH_KEY"


class VaultError(Exception):
    """凭证加解密失败 (密钥缺失或密文非法)."""


def generate_key() -> str:
    """生成一个新的 Fernet 密钥 (str, 可直接写入 ``JH_KEY``)."""
    return Fernet.generate_key().decode("ascii")


def _resolve_key(key: str | bytes | None) -> bytes:
    raw = key if key is not None else os.environ.get(ENV_KEY)
    if not raw:
        raise VaultError(
            f"缺少加密密钥: 请设置环境变量 {ENV_KEY} 或显式传入 key"
        )
    if isinstance(raw, str):
        raw = raw.encode("ascii", "ignore")
    return raw


def get_fernet(key: str | bytes | None = None) -> Fernet:
    """根据 ``key`` (或环境变量 ``JH_KEY``) 构造 Fernet 实例."""
    try:
        return Fernet(_resolve_key(key))
    except (ValueError, TypeError) as exc:  # 非法 base64/长度
        raise VaultError(f"非法 Fernet 密钥: {exc}") from exc


def encrypt_dict(cred: dict[str, Any], key: str | bytes | None = None) -> bytes:
    """把凭证字典加密成字节串."""
    fernet = get_fernet(key)
    payload = json.dumps(cred, ensure_ascii=False).encode("utf-8")
    return fernet.encrypt(payload)


def decrypt_dict(
    blob: bytes | str, key: str | bytes | None = None
) -> dict[str, Any]:
    """把密文解密成凭证字典."""
    fernet = get_fernet(key)
    if isinstance(blob, str):
        blob = blob.encode("utf-8")
    try:
        data = fernet.decrypt(bytes(blob))
    except InvalidToken as exc:
        raise VaultError("密文解密失败 (密钥不匹配或数据损坏)") from exc
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VaultError(f"解密结果不是合法 JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise VaultError("解密结果不是 JSON 对象")
    return obj
