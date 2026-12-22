# Python backend

Defaults: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.x with psycopg 3, `logging`,
pytest. `src/` layout with one package. Existing project choices win.

## Layout

```
api/
  pyproject.toml
  src/<pkg>/                              e.g. src/shop_api/
    __init__.py
    entry/
      __init__.py
      main.py                             entry point: builds the app, includes routers
      config.py                           settings from the environment
    features/
      __init__.py
      orders/
        __init__.py
        domain/
          __init__.py
          order.py                        entities and rules, no I/O
        use_cases/
          __init__.py
          place_order.py                  one file per use case
        adapters/
          __init__.py
          router.py                       FastAPI APIRouter, Pydantic request/response models
          repository.py                   SQLAlchemy queries for this feature
          models.py                       SQLAlchemy table models
        ports.py                          interfaces the use cases need (Protocol)
    shared/
      __init__.py
      domain/
        __init__.py
      adapters/
        __init__.py
        errors.py                         maps domain exceptions to HTTP
        database.py                       engine, session dependency
  tests/
    conftest.py
    orders/
      use_cases/
        test_place_order.py
      adapters/
        test_router.py
```

Every `.py` file is under `src/<pkg>/features/<feature>/`, `src/<pkg>/shared/` or
`src/<pkg>/entry/`, or is one of `src/<pkg>/{__init__,__main__}.py` (omi-check). Names
snake_case. Inside a feature, `domain` imports nothing from the other layers, `use_cases`
imports `domain` and `ports.py`, and `adapters` implement `ports.py`; only `entry/` wires
them together.

## Entry and wiring

```python
# src/shop_api/entry/main.py
from fastapi import FastAPI
from ..features.orders.adapters.router import router as orders_router
from ..shared.adapters.errors import install_error_handlers

app = FastAPI()
app.include_router(orders_router, prefix="/orders", tags=["orders"])
install_error_handlers(app)
```

Run with `uvicorn shop_api.entry.main:app`. Each feature's `adapters/router.py` declares
`router = APIRouter()` and gets its use case through `Depends`. The router, the
SQLAlchemy repository and the models are adapters; the Pydantic request and response
models sit with the router.

## Config, errors, logging

- `entry/config.py` reads `os.environ` (or `pydantic-settings` if the project has it) into
  one settings object created once; a missing required value raises at start-up.
- A feature raises its own exceptions from `domain/` (`class OrderNotFound(Exception)`);
  an adapter in `shared/adapters/` maps them to HTTP status codes with
  `app.exception_handler`. Routers do not catch and re-raise generic errors.
- `logging.getLogger(__name__)` per module; configure handlers once in `entry/main.py`.
  Use `extra={...}` for fields, never log secrets.

## Data access from the database project

Write SQLAlchemy 2.x models (`DeclarativeBase`, `Mapped[...]`, `mapped_column`) in
`adapters/models.py` that match the table files in `database/<db_name>/public/tables/`
exactly: same table and column names, types, nullability and foreign keys. The defaults
do not match PostgreSQL's usual types: `Mapped[int]` maps to `integer` and
`Mapped[datetime]` to `timestamp` without time zone, so write
`mapped_column(BigInteger, Identity(always=True), primary_key=True)` for a `bigint`
identity and `DateTime(timezone=True)` for `timestamptz`. Do not call
`metadata.create_all()` and do not add Alembic in a new project: the database project owns
the schema. A schema change goes through the `database` skill first, then the model is
updated to match.

Sessions: one `Session` per request from a dependency in `shared/adapters/database.py`;
the use case receives the repository (typed by the port in `ports.py`), the repository
receives the session.

## Tests

`pytest` from the app folder (`pythonpath = ["src"]` in `pyproject.toml`). Tests live in
`tests/<feature>/<layer>/test_x.py`, mirroring `features/`. Use case tests pass a fake
repository; router tests use `fastapi.testclient.TestClient` with
`app.dependency_overrides` for the use case.
