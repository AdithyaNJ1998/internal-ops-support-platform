"""PostgreSQL access through one connection pool.

Use `transaction()` in routes. It hands out a connection that commits when the block ends and
rolls back if anything raises, so every write and its activity row land together.
"""
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from config import settings

_pool: ConnectionPool | None = None


def init_pool() -> None:
    global _pool
    if _pool is not None:
        return
    pool = ConnectionPool(
        conninfo=settings.conninfo(),
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
        kwargs={"row_factory": dict_row},
        open=False,
    )
    pool.open(wait=True, timeout=15)
    _pool = pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool:
    if _pool is None:
        init_pool()
    assert _pool is not None
    return _pool


@contextmanager
def transaction() -> Iterator[psycopg.Connection]:
    """A pooled connection inside one transaction."""
    with get_pool().connection() as conn:
        yield conn


def get_connection() -> psycopg.Connection:
    """A standalone connection (scripts and tests). Prefer transaction() in routes."""
    return psycopg.connect(settings.conninfo(), row_factory=dict_row)
