from src.config.config import get_logger
from src.connection_management.http_client import AsyncHTTPClientManager

from typing import Tuple


LOGGER = get_logger(__name__)

class GeocodingServiceClient:
    def __init__(
        self,
        base_url: str,
    ):
        self.client_manager = AsyncHTTPClientManager(base_url=base_url)

    async def open(self):
        await self.client_manager.open()

    async def get_address_coordinates(self, address) -> Tuple[float, float]:
        try:
            client = await self.client_manager.get_client()
            r = await client.get("/search", params={
                'format': 'jsonv2',
                'q': address
            })
            r.raise_for_status()
            contents = r.json()
            lat = float(contents['lat'])
            long = float(contents['lng'])
            return (long, lat)
        except Exception:
            LOGGER.error(f'Failed to get geocode for {address}', exc_info=True)
            raise

    async def close(self):
        await self.client_manager.close()