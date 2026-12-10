"""Web 访问口令 (HTTP Basic) 的测试: 公网部署时的唯一一道门."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobhunt.web import create_app
from jobhunt.web.app import ACCESS_PASSWORD_ENV, ACCESS_USER_ENV

CODE = "unit-test-access-code"


@pytest.fixture(autouse=True)
def _no_env_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """避免本机环境变量影响测试."""
    monkeypatch.delenv(ACCESS_PASSWORD_ENV, raising=False)
    monkeypatch.delenv(ACCESS_USER_ENV, raising=False)


def _client(tmp_path: Path, **kwargs: object) -> TestClient:
    return TestClient(create_app(tmp_path / "t.sqlite", **kwargs))


def test_without_code_everything_is_open(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/").status_code == 200
    assert client.get("/api/accounts").status_code == 200


def test_missing_credentials_is_rejected(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE)
    for path in ("/", "/api/accounts", "/api/jobs"):
        resp = client.get(path)
        assert resp.status_code == 401, path
        assert resp.headers["www-authenticate"].startswith("Basic")


def test_wrong_code_is_rejected(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE)
    assert client.get("/api/accounts", auth=("me", "wrong")).status_code == 401
    assert client.get("/api/accounts", auth=("me", "")).status_code == 401


def test_correct_code_is_accepted_with_any_username(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE)
    assert client.get("/api/accounts", auth=("me", CODE)).status_code == 200
    assert client.get("/api/accounts", auth=("", CODE)).status_code == 200


def test_malformed_authorization_header_is_rejected(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE)
    for value in ("Basic !!!not-base64!!!", "Bearer abc", "Basic "):
        resp = client.get("/api/accounts", headers={"Authorization": value})
        assert resp.status_code == 401, value


def test_healthz_needs_no_code_and_leaks_nothing(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE)
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_code_is_read_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ACCESS_PASSWORD_ENV, CODE)
    client = _client(tmp_path)
    assert client.get("/api/accounts").status_code == 401
    assert client.get("/api/accounts", auth=("me", CODE)).status_code == 200


def test_explicit_argument_overrides_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ACCESS_PASSWORD_ENV, "from-env")
    client = _client(tmp_path, access_code=CODE)
    assert client.get("/api/accounts", auth=("me", CODE)).status_code == 200
    assert client.get("/api/accounts", auth=("me", "from-env")).status_code == 401


def test_username_is_enforced_when_configured(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE, access_user="admin")
    assert client.get("/api/accounts", auth=("admin", CODE)).status_code == 200


def test_wrong_username_is_rejected_even_with_right_code(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE, access_user="admin")
    assert client.get("/api/accounts", auth=("me", CODE)).status_code == 401
    assert client.get("/api/accounts", auth=("", CODE)).status_code == 401
    assert client.get("/api/accounts", auth=("admin", "wrong")).status_code == 401


def test_healthz_stays_open_with_username_configured(tmp_path: Path) -> None:
    client = _client(tmp_path, access_code=CODE, access_user="admin")
    assert client.get("/healthz").status_code == 200


def test_username_is_read_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ACCESS_PASSWORD_ENV, CODE)
    monkeypatch.setenv(ACCESS_USER_ENV, "admin")
    client = _client(tmp_path)
    assert client.get("/api/accounts", auth=("admin", CODE)).status_code == 200
    assert client.get("/api/accounts", auth=("me", CODE)).status_code == 401
