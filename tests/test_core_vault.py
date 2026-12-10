"""vault.py 单元测试: 密钥生成、加解密与错误处理."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from jobhunt import vault


def test_generate_key_is_valid_fernet():
    key = vault.generate_key()
    assert Fernet(key.encode("ascii")) is not None


def test_roundtrip_with_explicit_key():
    key = vault.generate_key()
    cred = {"cookie": "abc", "token": "xyz", "nested": {"a": 1}}
    blob = vault.encrypt_dict(cred, key=key)
    assert isinstance(blob, bytes)
    assert vault.decrypt_dict(blob, key=key) == cred


def test_uses_env_key(monkeypatch):
    key = vault.generate_key()
    monkeypatch.setenv(vault.ENV_KEY, key)
    blob = vault.encrypt_dict({"user": "u1"})
    assert vault.decrypt_dict(blob) == {"user": "u1"}


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv(vault.ENV_KEY, raising=False)
    with pytest.raises(vault.VaultError):
        vault.encrypt_dict({"a": 1})
    with pytest.raises(vault.VaultError):
        vault.decrypt_dict(b"whatever")


def test_wrong_key_raises():
    key1 = vault.generate_key()
    key2 = vault.generate_key()
    blob = vault.encrypt_dict({"a": 1}, key=key1)
    with pytest.raises(vault.VaultError):
        vault.decrypt_dict(blob, key=key2)


def test_invalid_key_raises():
    with pytest.raises(vault.VaultError):
        vault.get_fernet("not-a-valid-fernet-key")


def test_decrypt_accepts_str_blob():
    key = vault.generate_key()
    blob = vault.encrypt_dict({"a": "中文"}, key=key)
    assert vault.decrypt_dict(blob.decode("utf-8"), key=key) == {"a": "中文"}
