from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware

from src.config.config import get_logger, SETTINGS
from src.db.postgis_db import PostgisDB
from src.clients.geocoding_service_client import GeocodingServiceClient
from src.clients.payments_service_client import PaymentsServiceClient
from src.routers.orders_router import router as orders_router
from src.services.orders_service import OrdersService

LOGGER = get_logger(__name__)

_postgis = PostgisDB(
    host=SETTINGS.POSTGRES_HOST,
    port=SETTINGS.POSTGRES_PORT,
    db_name=SETTINGS.POSTGRES_DB,
    user=SETTINGS.POSTGRES_USER,
    password=SETTINGS.POSTGRES_PASSWORD,
    min_num_connections=SETTINGS.MIN_NUM_PG_DB_CONNECTIONS_PER_WORKER,
    max_num_connections=SETTINGS.MAX_NUM_PG_DB_CONNECTIONS_PER_WORKER
)

_geocoding_service_client = GeocodingServiceClient(base_url=SETTINGS.GEOCODING_SERVICE_HOST)
_payments_service_client = PaymentsServiceClient()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # open clients/connection pools
    await _postgis.open(fail_on_err=True)
    LOGGER.info('PG DB opened!')
    await _postgis.bootstrap()
    LOGGER.info('DB Bootstrapped!')

    await _geocoding_service_client.open()
    await _payments_service_client.open()

    app.state.orders_service = OrdersService(
        postgisdb=_postgis,
        geocoding_service_client=_geocoding_service_client,
        payments_service_client=_payments_service_client
    )

    LOGGER.info('Service is now ready for use!')
    yield

    # close clients/connection pools
    for module_name, _module in [
        ('postgres', _postgis),
        ('geocoding_service_client', _geocoding_service_client),
        ('payments_service_client', _payments_service_client)
    ]:
        try:
            _postgis.close()
        except Exception:
            LOGGER.error(f'Failed to close module {str(module_name)}', exc_info=True)

app = FastAPI(lifespan=lifespan)
app.include_router(orders_router)

app.add_middleware(GZipMiddleware, minimum_size=1000)
