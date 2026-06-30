from __future__ import annotations
import asyncio
from decimal import Decimal
from enum import Enum, StrEnum
import json
from logging import Logger
import os
from psycopg import sql
from psycopg.rows import dict_row
from typing import Any, Dict, Optional, Tuple

from src.connection_management.pg_connection_pool import AsyncPGConnectionPoolManager
from src.config.config import get_logger
from src.config.constants import OrderStatus


LOGGER = get_logger(__name__)
BOOTSTRAP_SQL_FILES_DIR = 'bootstrapping'
BOOTSTRAP_SEEDING_FILES_DIR = 'bootstrapping/test_data'
BOOTSTRAP_SQL_FILES_ORDERED = [
    'init_pg_db.sql',
]

ALLOWED_OPS = {'=', '!=', '<>', '<', '<=', '>', '>='}
ALLOWED_DIRECTIONS = {'ASC', 'DESC'}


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
        self._col_type_cache: Dict[str, Dict[str, str]] = {}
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

    async def open(self, fail_on_err=False):
        try:
            await self.connection_pool_manager.open()
        except Exception as e:
            LOGGER.error('Failed to open Postgres DB Connection Pool Manager', exc_info=True)
            if fail_on_err:
                raise e

    async def close(self):
        try:
            await self.connection_pool_manager.close()
        except Exception:
            LOGGER.error('Failed to close Postgres DB Connection Pool Manager', exc_info=True)

    async def bootstrap(self) -> None:
        ddl_statements = []
        for script in BOOTSTRAP_SQL_FILES_ORDERED:
            file_path = os.path.join(BOOTSTRAP_SQL_FILES_DIR, script)
            with open(file_path, 'r') as f:
                ddl_statements.append(' '.join(f.readlines()).strip())

        conn = await self.connection_pool_manager.acquire_connection()
        try:
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_lock(hashtext(%s))", ("bootstrap",))
                for stmt in ddl_statements:
                    await cur.execute(stmt)
                await cur.execute("SELECT pg_advisory_unlock(hashtext(%s))", ("bootstrap",))
            await conn.commit()
            test_data_seeder = TestDataSeeder()
            await test_data_seeder.seed_database(db=self, seed_dir=BOOTSTRAP_SEEDING_FILES_DIR, logger=LOGGER)
        finally:
            await self.connection_pool_manager.release_connection(conn)



    # ----- column-type introspection (drives geography/uuid handling) -----

    async def _column_types(self, conn, table: str) -> Dict[str, str]:
        table = str(table)
        cached = self._col_type_cache.get(table)
        if cached is not None:
            return cached
        async with self._col_type_cache_lock:
            cached = self._col_type_cache.get(table)
            if cached is not None:
                return cached
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    SELECT column_name, udt_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = %s
                    """,
                    (table,),
                )
                rows = await cur.fetchall()
            types = {r['column_name']: r['udt_name'] for r in rows}
            self._col_type_cache[table] = types
            return types

    @staticmethod
    def _op(op: str) -> str:
        if op not in ALLOWED_OPS:
            raise ValueError(f'Unsupported operator: {op}')
        return op

    @staticmethod
    def _coerce(value: Any) -> Any:
        return value.value if isinstance(value, Enum) else value

    @staticmethod
    def _placeholder(col: str, col_types: Dict[str, str]) -> sql.Composable:
        udt = col_types.get(col)
        if udt and udt != 'geography':
            return sql.SQL("%s::") + sql.SQL(udt)
        return sql.SQL("%s")

    def _bind(self, col: str, value: Any, col_types: Dict[str, str]) -> Tuple[sql.Composable, list]:
        # Returns (placeholder_sql, params). Geography expands to two params.
        if col_types.get(col) == 'geography':
            lon, lat = value
            return sql.SQL("ST_SetSRID(ST_MakePoint(%s, %s), 4326)"), [lon, lat]
        return self._placeholder(col, col_types), [self._coerce(value)]

    def _projection(self, col_types: Dict[str, str]) -> sql.Composable:
        parts = []
        for col, udt in col_types.items():
            ident = sql.Identifier(col)
            if udt == 'geography':
                parts.append(sql.SQL("ST_X({c}::geometry) AS {a}").format(
                    c=ident, a=sql.Identifier(f'{col}__geo_lon')))
                parts.append(sql.SQL("ST_Y({c}::geometry) AS {a}").format(
                    c=ident, a=sql.Identifier(f'{col}__geo_lat')))
            elif udt == 'uuid':
                parts.append(sql.SQL("{c}::text AS {c}").format(c=ident))
            else:
                parts.append(ident)
        return sql.SQL(', ').join(parts)

    @staticmethod
    def _collapse_geo(row: Optional[dict], col_types: Dict[str, str]) -> Optional[dict]:
        if row is None:
            return None
        for col, udt in col_types.items():
            if udt == 'geography':
                lon = row.pop(f'{col}__geo_lon', None)
                lat = row.pop(f'{col}__geo_lat', None)
                row[col] = (lon, lat) if lon is not None and lat is not None else None
        return row

    def _order_by(self, order_by: Optional[list[str]]) -> sql.Composable:
        if not order_by:
            return sql.SQL("")
        parts = []
        for clause in order_by:
            tokens = clause.split()
            col = tokens[0]
            direction = tokens[1].upper() if len(tokens) > 1 else 'ASC'
            if direction not in ALLOWED_DIRECTIONS:
                raise ValueError(f'Unsupported order direction: {direction}')
            parts.append(sql.SQL("{} {}").format(sql.Identifier(col), sql.SQL(direction)))
        return sql.SQL(" ORDER BY ") + sql.SQL(', ').join(parts)

    # ----- reads -----

    async def get_row(self, table: str, pk_col: str, pk: Any) -> Optional[dict]:
        conn = await self.connection_pool_manager.acquire_connection()
        try:
            col_types = await self._column_types(conn, table)
            query = sql.SQL("SELECT {proj} FROM {table} WHERE {pk} = {ph}").format(
                proj=self._projection(col_types),
                table=sql.Identifier(str(table)),
                pk=sql.Identifier(pk_col),
                ph=self._placeholder(pk_col, col_types),
            )
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(query, [self._coerce(pk)])
                row = await cur.fetchone()
            return self._collapse_geo(row, col_types)
        finally:
            await self.connection_pool_manager.release_connection(conn)

    async def get_rows_composite(
        self,
        table: str,
        where: dict[str, tuple[str, Any]],
        composite_key_cols: Optional[list[str]],
        composite_key_vals: Optional[list[Any]],
        composite_key_operator: Optional[str],
        order_by: Optional[list[str]],
        limit: Optional[int] = None,
    ) -> list[dict]:
        conn = await self.connection_pool_manager.acquire_connection()
        try:
            col_types = await self._column_types(conn, table)
            clauses, params = [], []

            for col, (op, value) in (where or {}).items():
                ph, p = self._bind(col, value, col_types)
                clauses.append(sql.SQL("{} {} {}").format(
                    sql.Identifier(col), sql.SQL(self._op(op)), ph))
                params.extend(p)

            if composite_key_cols and composite_key_vals:
                if len(composite_key_cols) != len(composite_key_vals):
                    raise ValueError('composite_key_cols and composite_key_vals length mismatch')
                cols_sql = sql.SQL(', ').join(sql.Identifier(c) for c in composite_key_cols)
                vals_sql, vals_params = [], []
                for c, v in zip(composite_key_cols, composite_key_vals):
                    ph, p = self._bind(c, v, col_types)
                    vals_sql.append(ph)
                    vals_params.extend(p)
                clauses.append(sql.SQL("({}) {} ({})").format(
                    cols_sql,
                    sql.SQL(self._op(composite_key_operator)),
                    sql.SQL(', ').join(vals_sql),
                ))
                params.extend(vals_params)

            where_sql = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(clauses) if clauses else sql.SQL("")
            limit_sql = sql.SQL("")
            if limit is not None:
                limit_sql = sql.SQL(" LIMIT %s")
                params.append(limit)

            query = sql.SQL("SELECT {proj} FROM {table}{where}{order}{limit}").format(
                proj=self._projection(col_types),
                table=sql.Identifier(str(table)),
                where=where_sql,
                order=self._order_by(order_by),
                limit=limit_sql,
            )
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(query, params)
                rows = await cur.fetchall()
            return [self._collapse_geo(r, col_types) for r in rows]
        finally:
            await self.connection_pool_manager.release_connection(conn)

    # ----- writes -----

    async def _upsert(self, conn, table: str, pk_col: str, payload: dict[str, Any]) -> Optional[dict]:
        col_types = await self._column_types(conn, table)
        proj = self._projection(col_types)
        table_id = sql.Identifier(str(table))
        pk_cols = [c.strip() for c in pk_col.split(',')]
        have_pk = all(c in payload for c in pk_cols)

        if have_pk:
            set_cols = [c for c in payload if c not in pk_cols]
            if set_cols:
                set_parts, params = [], []
                for c in set_cols:
                    ph, p = self._bind(c, payload[c], col_types)
                    set_parts.append(sql.SQL("{} = {}").format(sql.Identifier(c), ph))
                    params.extend(p)
                where_parts = []
                for c in pk_cols:
                    where_parts.append(sql.SQL("{} = {}").format(
                        sql.Identifier(c), self._placeholder(c, col_types)))
                    params.append(self._coerce(payload[c]))
                query = sql.SQL("UPDATE {t} SET {s} WHERE {w} RETURNING {proj}").format(
                    t=table_id,
                    s=sql.SQL(', ').join(set_parts),
                    w=sql.SQL(" AND ").join(where_parts),
                    proj=proj,
                )
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(query, params)
                    row = await cur.fetchone()
                if row is not None:
                    return self._collapse_geo(row, col_types)
            # pk present but no existing row -> fall through to INSERT

        cols = list(payload.keys())
        val_sql, params = [], []
        for c in cols:
            ph, p = self._bind(c, payload[c], col_types)
            val_sql.append(ph)
            params.extend(p)
        query = sql.SQL("INSERT INTO {t} ({cols}) VALUES ({vals}) RETURNING {proj}").format(
            t=table_id,
            cols=sql.SQL(', ').join(sql.Identifier(c) for c in cols),
            vals=sql.SQL(', ').join(val_sql),
            proj=proj,
        )
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            row = await cur.fetchone()
        return self._collapse_geo(row, col_types)

    async def upsert_row(self, table: str, pk_col: str, payload: dict[str, Any]) -> Optional[dict]:
        conn = await self.connection_pool_manager.acquire_connection()
        try:
            async with conn.transaction():
                return await self._upsert(conn, table, pk_col, payload)
        finally:
            await self.connection_pool_manager.release_connection(conn)

    async def upsert_rows_atomic(self, payloads: list[dict[str, Any]]) -> None:
        if not payloads:
            return
        conn = await self.connection_pool_manager.acquire_connection()
        try:
            async with conn.transaction():
                for p in payloads:
                    await self._upsert(conn, p['table'], p['pk_col'], p['payload'])
        finally:
            await self.connection_pool_manager.release_connection(conn)

    # ----- inventory -----

    async def reserve_order_inventory(self, order_id: str) -> tuple[Optional[str], Optional[Decimal]]:
        conn = await self.connection_pool_manager.acquire_connection()
        try:
            async with conn.transaction():
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        """
                        SELECT ST_X(delivery_coordinates::geometry) AS lon,
                               ST_Y(delivery_coordinates::geometry) AS lat
                        FROM orders WHERE order_id = %s::uuid
                        """,
                        (order_id,),
                    )
                    order = await cur.fetchone()
                    if order is None:
                        raise ValueError(f'Unrecognized order {order_id}')

                    await cur.execute(
                        "SELECT product_id, quantity FROM order_items WHERE order_id = %s::uuid",
                        (order_id,),
                    )
                    wanted = {r['product_id']: r['quantity'] for r in await cur.fetchall()}
                    if not wanted:
                        return None, None

                    await cur.execute(
                        """
                        SELECT i.warehouse_id::text AS warehouse_id
                        FROM inventory i
                        JOIN order_items oi
                          ON oi.order_id = %s::uuid
                         AND oi.product_id = i.product_id
                         AND i.quantity >= oi.quantity
                        JOIN warehouses wh ON wh.warehouse_id = i.warehouse_id
                        GROUP BY i.warehouse_id, wh.location
                        HAVING count(*) = %s
                        ORDER BY wh.location <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
                        """,
                        (order_id, len(wanted), order['lon'], order['lat']),
                    )
                    candidates = [r['warehouse_id'] for r in await cur.fetchall()]

                    product_ids = list(wanted.keys())
                    for warehouse_id in candidates:
                        await cur.execute(
                            """
                            SELECT product_id, quantity, individual_price
                            FROM inventory
                            WHERE warehouse_id = %s::uuid AND product_id = ANY(%s)
                            ORDER BY product_id
                            FOR UPDATE
                            """,
                            (warehouse_id, product_ids),
                        )
                        stock = {r['product_id']: r for r in await cur.fetchall()}
                        if any(pid not in stock or stock[pid]['quantity'] < qty
                               for pid, qty in wanted.items()):
                            continue

                        amount = sum(
                            (stock[pid]['individual_price'] * qty for pid, qty in wanted.items()),
                            Decimal('0'),
                        )
                        for pid, qty in wanted.items():
                            await cur.execute(
                                """
                                UPDATE inventory SET quantity = quantity - %s
                                WHERE warehouse_id = %s::uuid AND product_id = %s
                                """,
                                (qty, warehouse_id, pid),
                            )
                        await cur.execute(
                            "UPDATE orders SET warehouse_id = %s::uuid, amount = %s WHERE order_id = %s::uuid",
                            (warehouse_id, amount, order_id),
                        )
                        return warehouse_id, amount

                    return None, None
        finally:
            await self.connection_pool_manager.release_connection(conn)

    async def restock_order_inventory(self, order_id: str, order_status: OrderStatus) -> None:
        conn = await self.connection_pool_manager.acquire_connection()
        try:
            async with conn.transaction():
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "SELECT warehouse_id::text AS warehouse_id FROM orders WHERE order_id = %s::uuid",
                        (order_id,),
                    )
                    order = await cur.fetchone()
                    if order is None:
                        raise ValueError(f'Unrecognized order {order_id}')

                    warehouse_id = order['warehouse_id']
                    if warehouse_id is not None:
                        await cur.execute(
                            "SELECT product_id, quantity FROM order_items WHERE order_id = %s::uuid",
                            (order_id,),
                        )
                        for item in await cur.fetchall():
                            await cur.execute(
                                """
                                UPDATE inventory SET quantity = quantity + %s
                                WHERE warehouse_id = %s::uuid AND product_id = %s
                                """,
                                (item['quantity'], warehouse_id, item['product_id']),
                            )

                    await cur.execute(
                        "UPDATE orders SET status = %s WHERE order_id = %s::uuid",
                        (str(order_status), order_id),
                    )
        finally:
            await self.connection_pool_manager.release_connection(conn)

class TestDataSeeder:
    """
    Seed loader for local/dev databases.

    Reads the JSON fixtures under bootstrapping/seed/ and bulk-inserts them through
    the same PostgisDB type machinery the app uses for its own writes (column-type
    introspection + geography/uuid/numeric/timestamptz binding), so the seed path
    can't drift from the real write path.

    Notes
    -----
    * Insert order respects FK dependencies.
    * Geography columns are stored from [lon, lat] via ST_MakePoint(lon, lat), matching
      the convention everywhere else in the codebase.
    * INSERT ... ON CONFLICT (pk) DO NOTHING makes seeding idempotent and safe to
      re-run / safe against concurrent workers (paired with an advisory lock).
    * Rows may carry extra keys for human readability (e.g. warehouses.json has
      city/region); anything that isn't a real column is ignored.
    """

    def __init__(self):
        # (file, table, primary-key columns) in FK-safe insert order.
        self._SEED_PLAN: list[tuple[str, str, list[str]]] = [
            ("customers.json",   "customers",   ["customer_id"]),
            ("warehouses.json",  "warehouses",  ["warehouse_id"]),
            ("inventory.json",   "inventory",   ["warehouse_id", "product_id"]),
            ("payments.json",    "payments",    ["payment_id"]),
            ("orders.json",      "orders",      ["order_id"]),
            ("order_items.json", "order_items", ["order_id", "product_id"]),
        ]

        self._INSERT_BATCH = 1000


    def _build_insert(self, db: PostgisDB, table: str, columns: list[str], pk_cols: list[str],
                      col_types: dict[str, str]) -> sql.Composed:
        """One parameterized INSERT whose placeholder shape is constant across rows."""
        placeholders: list[sql.Composable] = []
        for col in columns:
            if col_types.get(col) == "geography":
                placeholders.append(sql.SQL("ST_SetSRID(ST_MakePoint(%s, %s), 4326)"))
            else:
                placeholders.append(db._placeholder(col, col_types))
        return sql.SQL(
            "INSERT INTO {t} ({cols}) VALUES ({vals}) ON CONFLICT ({pk}) DO NOTHING"
        ).format(
            t=sql.Identifier(table),
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns),
            vals=sql.SQL(", ").join(placeholders),
            pk=sql.SQL(", ").join(sql.Identifier(c) for c in pk_cols),
        )

    def _row_params(self, db: PostgisDB, row: dict[str, Any], columns: list[str],
                    col_types: dict[str, str]) -> list[Any]:
        params: list[Any] = []
        for col in columns:
            value = row.get(col)
            if col_types.get(col) == "geography":
                lon, lat = value          # [lon, lat]
                params.extend([lon, lat])
            else:
                params.append(db._coerce(value))
        return params


    async def seed_database(self, db: PostgisDB, seed_dir: str, logger: LOGGER) -> None:
        """Load all fixtures. `db` is a PostgisDB instance.

        Everything runs inside a single top-level transaction so it commits on exit
        (their pool rolls back any still-open transaction on release). The advisory
        lock is transaction-scoped (pg_advisory_xact_lock), so it auto-releases at
        commit and serializes seeding across workers; ON CONFLICT DO NOTHING keeps it
        idempotent regardless.
        """
        conn = await db.connection_pool_manager.acquire_connection()
        try:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("seed",))

                for filename, table, pk_cols in self._SEED_PLAN:
                    path = os.path.join(seed_dir, filename)
                    if not os.path.exists(path):
                        logger.warning(f"Seed file missing, skipping: {path}")
                        continue
                    with open(path, "r") as f:
                        rows = json.load(f)
                    if not rows:
                        continue

                    col_types = await db._column_types(conn, table)
                    columns = [c for c in rows[0].keys() if c in col_types]
                    query = self._build_insert(db, table, columns, pk_cols, col_types)

                    batch: list[list[Any]] = []
                    inserted = 0
                    async with conn.cursor() as cur:
                        for row in rows:
                            batch.append(self._row_params(db, row, columns, col_types))
                            if len(batch) >= self._INSERT_BATCH:
                                await cur.executemany(query, batch)
                                inserted += len(batch)
                                batch = []
                        if batch:
                            await cur.executemany(query, batch)
                            inserted += len(batch)
                    logger.info(f"Seeded {inserted} rows into {table}")
        finally:
            await db.connection_pool_manager.release_connection(conn)
