"""Dual data source routing: PostGIS + SQLServer."""

from __future__ import annotations

import os
import logging
from contextlib import contextmanager
from typing import Any

import psycopg2
import psycopg2.extras

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PostGIS connection
# ---------------------------------------------------------------------------

def _pg_dsn() -> str:
    return (
        f"host={os.getenv('PG_HOST', 'localhost')} "
        f"port={os.getenv('PG_PORT', '5432')} "
        f"dbname={os.getenv('PG_DB', 'spatialqa')} "
        f"user={os.getenv('PG_USER', 'postgres')} "
        f"password={os.getenv('PG_PASSWORD', 'spatialqa')}"
    )


@contextmanager
def get_pg_conn():
    """Yield a PostGIS connection (auto-closed)."""
    conn = psycopg2.connect(_pg_dsn())
    try:
        yield conn
    finally:
        conn.close()


def pg_query(sql: str, params: tuple | list | None = None) -> list[dict[str, Any]]:
    """Execute *read-only* SQL against PostGIS; return list of dicts."""
    with get_pg_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# SQLServer connection (Phase 2 — 宜居类数据)
# ---------------------------------------------------------------------------

def _mssql_available() -> bool:
    """Check if pymssql is installed and configured."""
    try:
        import pymssql  # noqa: F401
        return bool(os.getenv("MSSQL_HOST"))
    except ImportError:
        return False


def mssql_query(sql: str, params: tuple | None = None) -> list[dict[str, Any]]:
    """Execute read-only SQL against SQLServer (Phase 2)."""
    if not _mssql_available():
        raise RuntimeError("SQLServer not configured — set MSSQL_* env vars and install pymssql")
    import pymssql
    conn = pymssql.connect(
        server=os.getenv("MSSQL_HOST"),
        port=os.getenv("MSSQL_PORT", "1433"),
        database=os.getenv("MSSQL_DB"),
        user=os.getenv("MSSQL_USER"),
        password=os.getenv("MSSQL_PASSWORD"),
    )
    try:
        with conn.cursor(as_dict=True) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Router — 根据表名前缀自动路由
# ---------------------------------------------------------------------------

# 宜居类表前缀 → SQLServer
_MSSQL_PREFIXES = ("dim_", "fact_", "cache_", "param_", "gis_", "sim_")


def route_query(sql: str, params: tuple | None = None) -> list[dict[str, Any]]:
    """Auto-route SQL to PostGIS or SQLServer based on table prefixes."""
    sql_lower = sql.lower()
    if any(prefix in sql_lower for prefix in _MSSQL_PREFIXES):
        logger.info("Routing to SQLServer")
        return mssql_query(sql, params)
    logger.info("Routing to PostGIS")
    return pg_query(sql, params)
