"""Shared fixtures for the app suite.

Runs against the local Postgres, not a separate test database: every test gets a
connection with an open transaction that is rolled back at the end, so nothing it
writes survives. Routers call `db.commit()` themselves, which would normally end
that transaction, so the session runs inside a SAVEPOINT that is reopened after
each commit.
"""

import json
import os
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

# Redis-backed response caching would serve one test's payload to another.
os.environ["CACHE_ENABLED"] = "false"

from app.core.cache import IndexedRedisBackend
from app.core.config import cache_redis
from app.core.database import engine, get_db
from app.core.security import create_token
from app.enums import Gateway, Provider
from app.main import app
from app.models import ChatModel, City, User


@pytest_asyncio.fixture
async def connection() -> AsyncIterator[AsyncConnection]:
    conn = await engine.connect()
    await conn.begin()
    try:
        yield conn
    finally:
        # Discards everything the test wrote, committed or not.
        await conn.rollback()
        await conn.close()


@pytest_asyncio.fixture
async def db(connection: AsyncConnection) -> AsyncIterator[AsyncSession]:
    session = AsyncSession(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    try:
        yield session
    finally:
        await session.close()


@pytest_asyncio.fixture
async def client(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as async_client:
            yield async_client
    finally:
        app.dependency_overrides.clear()


AuthedUser = tuple[User, dict[str, str]]
MakeUser = Callable[[], Awaitable[AuthedUser]]


async def seed_cache_entry(key: str) -> None:
    """Through the backend, so `clear_cache` finds the key the way it finds a real entry."""
    await IndexedRedisBackend(cache_redis).set(key, b"cached", expire=60)


@pytest_asyncio.fixture
async def make_user(db: AsyncSession) -> MakeUser:
    """Create a user and return it with headers carrying a genuine access token.

    The token is signed by the app's own `create_token`, so requests go through the
    real `get_current_user` rather than a dependency override — which could not be
    keyed anyway, since every route holds its own `get_current_user()` closure.
    """

    async def _make() -> AuthedUser:
        user = User(email=f"test-{uuid4().hex}@example.com")
        db.add(user)
        await db.flush()
        token = create_token(user_id=user.id, session_id=uuid4())
        return user, {"Authorization": f"Bearer {token}"}

    return _make


@pytest_asyncio.fixture
async def user(make_user: MakeUser) -> AuthedUser:
    return await make_user()


@pytest.fixture
def auth_headers(user: AuthedUser) -> dict[str, str]:
    return user[1]


@pytest.fixture
def user_id(user: AuthedUser) -> UUID:
    return user[0].id


@pytest_asyncio.fixture
async def city_id(db: AsyncSession) -> UUID:
    """Days need a city; the restore and the dev seed both provide some."""
    found = await db.scalar(select(City.id).limit(1))
    assert found is not None, "no cities in the database; days cannot be created"
    return found


@pytest_asyncio.fixture
async def chat_model_id(db: AsyncSession) -> UUID:
    """AI rows need a model. The catalog sync that fills the table runs on app startup,
    which a migrated-from-scratch database has never had, so make one when it is empty."""
    found = await db.scalar(select(ChatModel.id).where(ChatModel.is_active == True).limit(1))
    if found is not None:
        return found

    model = ChatModel(
        label="Test Model", name="test-model", provider=Provider.other, gateway=Gateway.openai
    )
    db.add(model)
    await db.flush()
    return model.id


class StubAPI:
    """A loopback stand-in for an AI provider; respx can't see the SDKs' own HTTP stack."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.body: dict[str, Any] = {}
        self.seen: list[dict[str, str]] = []


@pytest.fixture
def stub_api() -> Iterator[StubAPI]:
    stub: StubAPI

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["content-length"]))
            stub.seen.append({k.lower(): v for k, v in self.headers.items()})
            body = json.dumps(stub.body).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    stub = StubAPI(f"http://127.0.0.1:{server.server_port}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()
