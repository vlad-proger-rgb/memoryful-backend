# memoryful-backend

FastAPI + async SQLAlchemy 2.1 + Celery. Runs entirely in Docker locally; the host has a
`.venv` for tooling only. Python 3.13.

## Commands

Everything runs against the local compose project. **Always name the env file explicitly.**

```bash
# start / rebuild the stack (from this directory)
docker compose -p memoryful --env-file .env.local -f docker/docker-compose.local.yml up --build

# one service
docker compose -p memoryful --env-file .env.local -f docker/docker-compose.local.yml up -d app

# typecheck (strict; covers app/ and mcp_server/)
docker exec memoryful-app-local mypy

# tests — always pass the path. Config is shared (root pyproject.toml), but each
# suite only runs in its own container: app/tests needs the DB and the full env.
docker exec memoryful-app-local pytest app/tests
docker exec memoryful-mcp-local pytest mcp_server/tests

# autogenerate a migration — inside the container, so the DB URL and driver match
docker exec memoryful-app-local alembic revision --autogenerate -m "name"

# apply it — restart the app container; its command runs `alembic upgrade head` on boot
docker compose -p memoryful --env-file .env.local -f docker/docker-compose.local.yml restart app
```

Containers: `memoryful-{app,mcp,db,redis,celery,seaweedfs,ollama,pubsub}-local`.
Swagger at `http://localhost:8000/docs`. SeaweedFS file browser at `:8888`.
Celery brokers through Pub/Sub everywhere — the emulator locally, the real service in prod.
The local DB is published on **5444**, not 5432.

**Lint and format with `ruff`** — it replaces black, isort and flake8. `ruff format` for
layout, `ruff check --fix` for imports and lint. It also formats python code blocks inside
**markdown**, so a snippet in `specs/` can fail CI on formatting while every `.py` is clean;
the edit hook only fires on python files and will not catch it. Config is in
`pyproject.toml`: line length **100**, and pycodestyle (`E`/`W`) deliberately not selected —
the formatter owns layout, and `E402`/`E712` misfire on deferred model imports and
SQLAlchemy filters like `Model.is_deleted == False`, where `not Model.is_deleted` would
silently change the SQL.

Two suites, one config. `mcp_server/tests` mocks the API at the httpx layer with `respx`.
`app/tests` drives the real app over `ASGITransport` against the local Postgres: each test
holds a connection with an open transaction that is rolled back afterwards, and the session
joins it via `create_savepoint` so the routers' own `db.commit()` calls don't end it.
Authentication uses a **real** token from `create_token`, not a dependency override —
`get_current_user` is a factory, so every route holds a different closure and there is no
single key to override. `mcp_server/pytest.ini` is dead: pytest picks the root
`pyproject.toml` as its configfile, so that is where `asyncio_mode` actually comes from.

## Conventions

- **`Msg[T]` envelope on every *success* response** — `code`, `msg`, `data`. Never a bare model.
  Errors are a different shape: `HTTPException` and the handlers in `app/core/exceptions.py`
  both return `{"detail": "..."}`. So the frontend sees two response shapes, and anything
  parsing responses must handle both. (Worth keeping in mind for the planned i18n keys —
  the error path has no `msg` field to carry one today.)
- **The wire format is camelCase.** Schemas inherit `CamelModel` from `fastapi_camelcase`,
  so `is_new_user` serializes as `isNewUser`. `Msg` itself is a plain `BaseModel`, so
  `code`/`msg`/`data` stay as-is. Python-side code always uses snake_case; only the JSON
  differs. A new schema that forgets `CamelModel` silently breaks the frontend contract.
- **Routers are thin.** No service layer: routers build SQLAlchemy statements directly and
  `await db.commit()` themselves. Match that; don't introduce a repository layer.
- **`Depends(get_current_user())`** — note the call. It yields a `UUID`.
- **Config comes from `get_settings()`, never module-level constants.** `app/core/settings.py`
  is a pydantic `Settings` class behind an `@lru_cache`d `get_settings()`. Values that never
  vary by environment are not settings — they belong in `app/constants/` or `app/enums/`.
- **Every statement filters on `user_id`.** That is the whole tenancy boundary, on writes
  as much as reads. `update(...).where(Model.id == id)` without `user_id` is a data leak.
- mypy is strict (`disallow_untyped_defs`, `warn_return_any`, `warn_unreachable`).
  Annotate everything, including decorators' targets.
- **Modern typing only.** Built-in generics (`list[T]`, `dict[K, V]`, `tuple[...]`,
  `type[T]`) and `X | None` — never `typing.List`, `typing.Dict`, or `Optional[X]`.
  `typing` is still the right import for `Annotated`, `Literal`, `Protocol`, `TypeVar`,
  `AsyncIterator` and friends.
- New router = two edits in `app/main.py`: the import block and `include_router`.
  Forgetting the second gives a silent 404.

## How things work (not bugs — don't "fix" these)

- **Settings resolve once, and loudly.** `REQUIRED_SECRETS` in `app/core/settings.py` is the
  whole story: every name in it is a required field with no default, and in production every
  one is fetched from GCP Secret Manager under its upper-cased name. Missing *or empty* fails
  the first `get_settings()` with a `SettingsError` naming the fields — pydantic renders input
  *values* into its own message, so never surface the `ValidationError` directly. Adding a
  credential means adding it to that set, to Secret Manager, and to `.env.local`; there is no
  optional tier, deliberately, because every soft default was a way to boot broken. The
  Secret Manager source runs on one gRPC channel and is ranked *below* the environment, so
  `.env.prod` can override any of them. `Settings` sets no `env_file` on purpose — compose
  supplies the environment, and the repo's own `.env` is host tooling holding a production
  connection string. A new required setting also goes in the `test (app)` job's `env:` in
  `.github/workflows/checks.yml`: CI reads no env file and fails at `alembic upgrade head`.
- **The sources hook is `settings_customise_sources`** — British spelling, as pydantic
  defines it. Spelled with a `z` it is simply a method nobody calls, so Secret Manager drops
  out with no error and local dev still passes, because dev sets everything from `.env.local`.
- **Cache invalidation crosses namespaces.** Reads use `@cached(namespace=...)`; a write
  must `clear_cache()` every namespace whose payload *embeds* the changed object, not just
  its own. Tags live inside day payloads, so `tags.py` clears `tags`, `days_list` and
  `days_detail`. Symptom of missing one: DB is right, UI is stale until the TTL expires.
  Always pass the acting `user_id` — cache keys are scoped per user, and omitting it clears
  the namespace for everyone.
- **Migrations apply on container start, not on hot-reload.** The compose `command:` is
  `alembic upgrade head && uvicorn ... --reload`. That chain runs once, when the container
  boots. `--reload` only restarts the uvicorn process when a file changes — it never re-runs
  the chain, so a newly generated revision sits unapplied until you
  `restart app`. Corollary: a broken migration *is* a boot failure — `&&` means uvicorn
  never starts, and the app container restart-loops (`restart: always`) with the Alembic
  error in its logs.
- **Three env files, and which one loads matters.** `.env.local` is committed with
  placeholders. `.env.local.secrets` is gitignored and loaded second by `env_file:`, so it
  wins — real keys go there, never in `.env.local`. A blank value in it *overrides* the
  placeholder with an empty string; delete the line instead. `.env` is host-tooling only and
  holds the **production** `BACKUP_SOURCE_URL` — never let compose load it.
- **Ollama is legacy and mostly unused.** AI now routes through Vertex (Gemini/Grok) and
  LangChain (Anthropic/OpenAI), set by `LLM_MODE` in `.env.local.secrets`. The `ollama`
  container still starts, but nothing depends on it unless `LLM_MODE=local` — which needs a
  manual `docker exec -it memoryful-ollama-local ollama pull llama3.1` (~4.7 GB) first.
  Don't propose pulling models as a fix unless local mode is explicitly the goal.
- **A one-shot `python -c` that calls `.delay()` publishes nothing.** kombu's Pub/Sub
  publisher batches on a background thread and flushes ~10ms later, so an interpreter that
  exits right after `.delay()` takes the message with it — no error, no task, and the worker
  looks broken. Long-lived processes (uvicorn, celery) are fine. To enqueue by hand, keep the
  process alive: `... generate_week_digest.delay(...); time.sleep(3)`.
- **Cached routes must exclude non-serializable dependencies.** `cache_key_builder` drops
  `_EXCLUDED_CACHE_KWARGS = {db, request, response, storage_service}` because the default
  builder `repr()`s them and bakes in a memory address. Add a new injected dependency to a
  `@cached` route without adding it to that set and the key changes every request — the
  cache silently never hits, with no error anywhere.
- **MCP tool schemas are cached, the tool objects are not** (`app/ai/mcp.py`). Each
  LangChain tool carries the user's bearer in its connection, so a shared tool would call
  the MCP server as the wrong user. The schemas are fetched once per process; locally the app
  also reloads on `mcp_server/` changes, so a new tool shows up without a restart.
- **`statement_cache_size: 0`** in the engine's `connect_args` is required by Neon's pooled
  endpoint — PgBouncer transaction pooling is incompatible with asyncpg's prepared-statement
  cache. Removing it breaks production and nothing local.
- **Postgres major must match** between the dump and the `db` image (currently **18**) —
  `PG_IMAGE` in `scripts/python/manage_backup.py` and the `db` image in the local compose file.
- `mcp_server/` is a standalone read-only MCP server over the same API, with its own
  `.env`, `requirements.mcp.txt` and pytest suite. New read endpoints usually want a tool there.

## Known defects

Tracked on the TickTick board, mostly in **FastAPI BE** and **Claude Backlog**, not here. Search it
before assuming any surprising behavior is intended; several things that look like design
choices are open tasks with write-ups.

## Rules

- **Changing production is off limits**: `docker-compose.vm.yml`, `scripts/deploy-app.sh`,
  deploying, anything that writes. Local work uses a restored *copy* — see `/db-refresh`.
  `.env.prod` itself is ordinary non-secret config and should be updated alongside
  `.env.local` when a new setting is added; real secrets come from GCP Secret Manager on
  the VM. **Observing** the live VM is allowed through the `production-analyzer` agent,
  which is held to a fixed read-only allow-list in `protect_prod.py`.
  **Reading those files is fine and often necessary** — the ban is on executing them, and
  the guard anchors on the *command word*, so `cat scripts/deploy-app.sh` passes. What still
  trips it is file *content* pushed through Bash: a heredoc whose lines begin with a denied
  command word parses as that command. Write those files with the Write tool.
- Generate revisions with `alembic revision`. Editing one by hand is fine when needed, such as
  adding a data step, as long as Alembic can't tell: never change `revision` or
  `down_revision`, or a revision that has already run in production.
