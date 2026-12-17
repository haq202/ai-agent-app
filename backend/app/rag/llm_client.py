from collections.abc import AsyncIterator

import httpx
from openai import AsyncOpenAI


class LLMClient:
    def __init__(self, base_url: str, model: str, api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = AsyncOpenAI(base_url=self.base_url, api_key=api_key, timeout=300)

    async def stream(
        self, messages: list[dict[str, str]], temperature: float, max_tokens: int
    ) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        try:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        finally:
            await stream.close()  # đóng kết nối khi ta dừng sớm (phát hiện lặp)

    async def complete(
        self, messages: list[dict[str, str]], temperature: float = 0.0, max_tokens: int = 256
    ) -> str:
        """Gọi không stream, dùng cho các bước ngắn như phân tích câu hỏi và chọn đoạn."""
        resp = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
        )
        return (resp.choices[0].message.content or "").strip()

    async def ping(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(f"{self.base_url}/models")
                return r.status_code < 500
        except httpx.HTTPError:
            return False