from psycopg import AsyncConnection
from psycopg.pq import TransactionStatus
from psycopg_pool import AsyncConnectionPool

from src.config.config import get_logger
from src.config.config import SETTINGS


LOGGER = get_logger(__name__)

CONNECTION_STR_TEMPLATE = """
    dbname={db_name}
    user={user}
    password={password}
    host={host}
    port={port}
"""


class AsyncPGConnectionPoolManager:
    """
    We primarily use the AsyncConnectionPool class to abstract the complexities of
    1. keeping a postgres connection alive and healthy
    2. fetching a postgres connection for a fastapi task
    """
    def __init__(
        self,
        host: str,
        port: int,
        db_name: str,
        user: str,
        password: str,
        min_num_connections: int = SETTINGS.MIN_NUM_PG_DB_CONNECTIONS_PER_WORKER,
        max_num_connections: int = SETTINGS.MAX_NUM_PG_DB_CONNECTIONS_PER_WORKER
    ):
        self.pool = None
        self.__connection_str = CONNECTION_STR_TEMPLATE.format(
            host=host, port=port, db_name=db_name, user=user, password=password
        )
        self.__max_num_connections = max_num_connections
        self.__min_num_connections = min_num_connections


    async def open(self):
        """
        Each GUnicorn worker is an independent process. With this configuration,
        each worker maintains a connection pool, with at least one living connection.
        The maximum number of connections to allow per pool is highly dependent
        on other factors like expected service traffic, database size/instance type, etc.
        """
        try:
            LOGGER.info('Creating PG Connection Pool...')
            self.pool = AsyncConnectionPool(
                self.__connection_str,
                min_size=self.__min_num_connections,
                max_size=self.__max_num_connections,
                open=False,
                max_idle=300,  # recycle connections idle > 5m
                max_lifetime=1800,  # hard cap on connection lifetime
                reconnect_timeout=25
            )

            LOGGER.info('Pool created! Opening pool...')
            await self.pool.open()
            LOGGER.info('Pool opened!')
        except Exception as e:
            LOGGER.error(f'Pool open failed: {e}', exc_info=True)
            raise e

    async def acquire_connection(self):
        if not self.pool or self.pool.closed:
            await self.open()
        return await self.pool.getconn(timeout=10)

    async def release_connection(self, connection: AsyncConnection):
        if not self.pool or self.pool.closed:
            LOGGER.warning(f'Pool is no longer open')
            return
        status = connection.info.transaction_status
        if status in (TransactionStatus.INTRANS, TransactionStatus.INERROR):
            await connection.rollback()
        await self.pool.putconn(connection)

    async def close(self):
        if self.pool and not self.pool.closed:
            await self.pool.close()
