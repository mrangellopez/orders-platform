import httpx
_CHROME_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"

class AsyncHTTPClientManager:
    def __init__(
            self,
            base_url: str,
            timeout_s: float = 120.0
    ):
        if not base_url.startswith(('http://', 'https://')):
            base_url = f'http://{base_url}'
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._client: httpx.AsyncClient | None = None

    async def open(self) -> None:
        if self._client:
            return
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout_s,
            headers={
                "content-type": "application/json",
                "user-agent": _CHROME_USER_AGENT
            },
        )

    async def close(self) -> None:
        if not self._client:
            return
        await self._client.aclose()
        self._client = None

    async def get_client(self) -> httpx.AsyncClient:
        if not self._client:
            await self.open()
        return self._client  # type: ignore[return-value]
