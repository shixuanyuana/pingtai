import asyncio
import time
from unittest.mock import AsyncMock

import httpx
import pytest

from app import main


@pytest.fixture
def login(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "auth.db")
    monkeypatch.setattr(main, "AUTH_LOCKS", {})
    monkeypatch.setattr(main, "REFRESH_ERRORS", {})
    main.init_db()
    with main.db() as conn:
        conn.executemany("INSERT INTO auth_profiles(environment_id,username,password_hash) VALUES(?,?,?)",
                         [(1, "default", "mock"), (2, "test", "mock")])
    post = AsyncMock(return_value=httpx.Response(200, request=httpx.Request("POST", "https://example.org"),
                     json={"code": 200, "data": {"token": "mock-token", "expires_in": 3600}}))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return post


def test_timer_only_refreshes_production(login):
    async def run():
        await asyncio.gather(main.refresh_production(), main.ensure_token(1))
        await main.refresh_production()
        assert login.await_count == 1
        assert 3590 <= main.token_status(1)["remaining"] <= 3600
        assert not main.token_status(2)["available"]
        with main.db() as conn:
            conn.execute("UPDATE auth_profiles SET token_expires_at=? WHERE environment_id=1", (int(time.time())+220,))
        await main.refresh_production()
        assert login.await_count == 2
        assert main.invalidate_rejected(httpx.Response(200, json={"code": 40003}), main.PROD_URL+"/mock", "mock-token")
        await main.refresh_production()
        assert login.await_count == 3
    asyncio.run(run())


def test_permissions_and_clear(login):
    async def run():
        for username in ("guest", "other"):
            await main.acquire_token(main.TokenLoginIn(environment_id=1, username=username, password="test", temporary=True))
        with main.db() as conn:
            conn.execute("UPDATE auth_profiles SET token='' WHERE environment_id=1")
        await main.refresh_production()
        assert login.await_count == 2 and main.token_status(1)["temporary"]
        with pytest.raises(main.HTTPException):
            await main.ensure_token(1)
        assert (await main.ensure_token(1, force=True))["username"] == "other"
        assert (await main.restore_login(1))["username"] == "default"
        await main.delete_auth_profile(1)
        await main.refresh_production()
        assert not main.token_status(1)["available"] and login.await_count == 4
    asyncio.run(run())


def test_failed_refresh_keeps_account(login):
    login.side_effect = httpx.ConnectError("offline")
    asyncio.run(main.refresh_production())
    assert main.token_status(1)["refresh_error"]
    assert main.token_status(1)["username"] == "default"
    login.side_effect = None
    asyncio.run(main.refresh_production())
    assert main.token_status(1)["available"] and not main.token_status(1)["refresh_error"]
