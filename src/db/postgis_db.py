from __future__ import annotations
import asyncio
from decimal import Decimal
from enum import StrEnum
import os
from psycopg import sql
from psycopg.rows import dict_row
from typing import Any, Dict, Iterable, Optional, Tuple

from src.connection_management.pg_connection_pool import AsyncPGConnectionPoolManager
from src.config.config import get_logger


LOGGER = get_logger(__name__)
BOOTSTRAP_SQL_FILES_DIR = 'bootstrapping'
BOOTSTRAP_SQL_FILES_ORDERED = [
    'init_pg_db.sql',
]

class Tables(StrEnum):
    ORDERS = 'orders'
    PAYMENTS = 'payments'
    WAREHOUSES = 'warehouses'
    CUSTOMERS = 'customers'
    ORDER_ITEMS = 'order_items'
    INVENTORY = 'inventory'


class PostgisDB:
    
    def __init__(
        self,
        host: str,
        port: int,
        db_name: str,
        user: str,
        password: str,
        min_num_connections: int,
        max_num_connections: int
    ):
        # Cache: (schema, table) -> {column_name: {"data_type": ..., "udt_name": ...}}
        self._col_type_cache: Dict[Tuple[str, str], Dict[str, Dict[str, str]]] = {}
        self._col_type_cache_lock = asyncio.Lock()
        self.connection_pool_manager = AsyncPGConnectionPoolManager(
            host=host,
            port=port,
            db_name=db_name,
            user=user,
            password=password,
            min_num_connections=min_num_connections,
            max_num_connections=max_num_connections,
        )

    async def open(
        self,
        fail_on_err=False
    ):
        try:
            await self.connection_pool_manager.open()
        except Exception as e:
            LOGGER.error(f'Failed to open Postgres DB Connection Pool Manager', exc_info=True)
            if fail_on_err:
                raise e

    async def close(self):
        try:
            await self.connection_pool_manager.close()
        except Exception as e:
            LOGGER.error(f'Failed to close Postgres DB Connection Pool Manager', exc_info=True)

    async def bootstrap(self) -> None:
        ddl_statements = []
        for script in BOOTSTRAP_SQL_FILES_ORDERED:
            file_path = os.path.join(BOOTSTRAP_SQL_FILES_DIR, script)
            with open(file_path, 'r') as f:
                statement = ' '.join(f.readlines()).strip()
                ddl_statements.append(statement)

        conn = await self.connection_pool_manager.acquire_connection()
        try:
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_lock(hashtext(%s))", ("bootstrap",))
                for stmt in ddl_statements:
                    await cur.execute(stmt)
                await cur.execute("SELECT pg_advisory_unlock(hashtext(%s))", ("bootstrap",))
            await conn.commit()
        finally:
            await self.connection_pool_manager.release_connection(conn)

    async def get_row(
        self,
        table: str,
        pk_col: str,
        pk: Any,
    ) -> Optional[dict]:
        # TODO: Implement
        # If the row exists, return it. If it doesn't, return None.
        # Errors should only be raised if there was an unexpected issue.
        return None

    async def get_rows(
        self,
        table: str,
        where: dict[str, tuple[str, Any]],
        order_by: Optional[str],
        limit: Optional[int] = None,
    ) -> list[dict]:
        # TODO: Implement
        # Should return a list of rows, or an empty list.
        # Errors should only be thrown for invalid inputs / unexpected errors
        return []

    async def upsert_row(
        self,
        table: str,
        pk_col: str,
        payload: dict[str, Any],
    ) -> Optional[dict]:
        # TODO: Implement. If the row exists, the upsert should effectively just update what's in the payload.
        # If the row does not exist, the upsert should succeed only if the row was successfully created,
        # e.g. all CHECK operations and type validates and REFERENCES succeeded with no issue.
        # Otherwise raise an Error
        """
        Implementation note:
        geography(Point,4326) round-trips. psycopg3 returns geography as EWKB hex by default,
        which won't coerce into tuple[float, float]. On read you need ST_X(location::geometry), ST_Y(location::geometry)
        (or ST_AsGeoJSON); on write you need ST_SetSRID(ST_MakePoint(lon, lat), 4326). Your generic payload-driven
        upsert_row can't treat location like an ordinary column — it needs a special case, otherwise you'll try to bind
        a Python tuple into a geography param.
        """
        return None

    async def upsert_rows_atomic(
        self,
        payloads: list[dict[str, Any]],
    ) -> None:
        # TODO: Implement
        # All or nothing atomic operation. If any one upsert fails, the transaction is aborded/reverted/rolled back.
        # In such case, an error is raised.
        """
        Implementation note:
        geography(Point,4326) round-trips. psycopg3 returns geography as EWKB hex by default,
        which won't coerce into tuple[float, float]. On read you need ST_X(location::geometry), ST_Y(location::geometry)
        (or ST_AsGeoJSON); on write you need ST_SetSRID(ST_MakePoint(lon, lat), 4326). Your generic payload-driven
        upsert_row can't treat location like an ordinary column — it needs a special case, otherwise you'll try to bind
        a Python tuple into a geography param.
        """
        return None

    async def reserve_order_inventory(
        self,
        order_id: str,
    ) -> tuple[Optional[str], Optional[Decimal]]:
        # TODO: Implement; return warehouse ID and order amount $$$
        # Returns None, None if inventory could not be secured. raises error for unrecognized Order ID.
        return None, None


    async def restock_order_inventory(
        self,
        order_id: str,
    ) -> None:
        # TODO: Implement; raises error upon failure/unrecognized Order ID
        return None
