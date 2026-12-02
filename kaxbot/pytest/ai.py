from collections import deque
from typing import Any, Deque, Dict, List, Optional

import pytest

from kaxbot.core import ai as ai_module

__all__ = ["FakeAIProvider", "fake_ai_provider", "ai"]


class FakeAIProvider(ai_module.AIProvider):
    """Offline provider that records requests and replays queued responses."""

    def __init__(self):
        self.requests: List[ai_module.AIRequest] = []
        self._queue: Deque[Any] = deque()
        self.closed = False

    def queue(
        self,
        text: str = "ok",
        *,
        input_tokens: int = 10,
        output_tokens: int = 5,
        cache_read_input_tokens: int = 0,
        stop_reason: str = "end_turn",
        model: Optional[str] = None,
        content: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        self._queue.append(
            dict(
                text=text,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_input_tokens=cache_read_input_tokens,
                stop_reason=stop_reason,
                model=model,
                content=content,
            )
        )

    def queue_error(self, error: Exception) -> None:
        self._queue.append(error)

    async def create(self, request: ai_module.AIRequest) -> ai_module.AIResponse:
        self.requests.append(request)
        item = self._queue.popleft() if self._queue else {"text": "ok"}
        if isinstance(item, Exception):
            raise item
        text = item.get("text", "ok")
        return ai_module.AIResponse(
            text=text,
            model=item.get("model") or request.model,
            stop_reason=item.get("stop_reason", "end_turn"),
            usage=ai_module.AIUsage(
                input_tokens=item.get("input_tokens", 10),
                output_tokens=item.get("output_tokens", 5),
                cache_read_input_tokens=item.get("cache_read_input_tokens", 0),
            ),
            content=item.get("content") or [{"type": "text", "text": text}],
        )

    async def close(self) -> None:
        self.closed = True


class _StubBot:
    def __init__(self):
        self.tokens: Dict[str, Dict[str, str]] = {}
        self.owner_ids = set()

    async def get_shared_api_tokens(self, service_name=None):
        if service_name is None:
            return self.tokens
        return dict(self.tokens.get(service_name, {}))

    async def is_owner(self, user) -> bool:
        return user.id in self.owner_ids


@pytest.fixture()
def fake_ai_provider():
    return FakeAIProvider()


@pytest.fixture()
async def ai(config, monkeypatch, fake_ai_provider):
    """The :mod:`kaxbot.core.ai` module wired to an isolated Config and a fake provider."""
    from kaxbot.core import Config

    with monkeypatch.context() as m:
        m.setattr(Config, "get_conf", lambda *args, **kwargs: config)
        # noinspection PyProtectedMember
        await ai_module._init(_StubBot())
    ai_module._user_calls.clear()
    ai_module.set_provider(fake_ai_provider)
    yield ai_module
    ai_module.set_provider(None)
    ai_module._user_calls.clear()
