# Python backend

Defaults: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.x with psycopg 3, `logging`,
pytest. `src/` layout with one package. Existing project choices win.

## Layout

```
api/
  pyproject.toml
  src/<pkg>/                         e.g. src/shop_api/
    main.py                          entry point: builds the app, includes routers
    config.py                        settings from the environment
    features/
      __init__.py
      orders/
        __init__.py
        router.py                    HTTP: FastAPI APIRouter, request/response models
        service.py                   business rules
        repository.py                SQLAlchemy queries for this feature
        models.py                    SQLAlchemy table models
        schemas.py                   Pydantic request/response models
    shared/
      __init__.py
      database.py                    engine, session dependency
      errors.py
  tests/
    conftest.py
    features/orders/test_service.py  test_router.py
```

Every `.py` file is under `src/<pkg>/features/<feature>/`, `src/<pkg>/shared/`, or is one
of `src/<pkg>/{__init__,__main__,main,app,config}.py` (omi-check). Names snake_case.

## Entry and wiring

```python
# src/shop_api/main.py
from fastapi import FastAPI
from .features.orders.router import router as orders_router
from .shared.errors import install_error_handlers

app = FastAPI()
app.include_router(orders_router, prefix="/orders", tags=["orders"])
install_error_handlers(app)
```

Run with `uvicorn shop_api.main:app`. Each feature's `router.py` declares
`router = APIRouter()` and gets its service through `Depends`.

## Config, errors, logging

- `config.py` reads `os.environ` (or `pydantic-settings` if the project has it) into one
  settings object created once; a missing required value raises at start-up.
- A feature raises its own exceptions (`class OrderNotFound(Exception)`); `shared/errors.py`
  maps them to HTTP status codes with `app.exception_handler`. Routers do not catch and
  re-raise generic errors.
- `logging.getLogger(__name__)` per module; configure handlers once in `main.py`. Use
  `extra={...}` for fields, never log secrets.

## Data access from the database project

Write SQLAlchemy 2.x models (`DeclarativeBase`, `Mapped[...]`, `mapped_column`) that
match the table files in `database/<db_name>/public/tables/` exactly: same table and
column names, types, nullability and foreign keys. The defaults do not match PostgreSQL's
usual types: `Mapped[int]` maps to `integer` and `Mapped[datetime]` to `timestamp`
without time zone, so write `mapped_column(BigInteger, Identity(always=True),
primary_key=True)` for a `bigint` identity and `DateTime(timezone=True)` for
`timestamptz`. Do not call `metadata.create_all()`
and do not add Alembic in a new project: the database project owns the schema. A schema
change goes through the `database` skill first, then the model is updated to match.

Sessions: one `Session` per request from a dependency in `shared/database.py`;
the service receives the repository, the repository receives the session.

## Tests

`pytest` from the app folder (`pythonpath = ["src"]` in `pyproject.toml`). Tests live in
`tests/`, mirroring `features/`. Service tests pass a fake repository; router tests use
`fastapi.testclient.TestClient` with `app.dependency_overrides` for the service.
