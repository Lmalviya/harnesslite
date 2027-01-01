import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from harnesslite.provider import OpenAIProvider
from harnesslite.types import Message, ProviderError

KEY = "sk-secret"
ANSWER = {"choices": [{"message": {"role": "assistant", "content": "Hello!"}}]}


def ask(
    handler: Callable[[httpx.Request], httpx.Response], key: str | None = None
) -> str:
    provider = OpenAIProvider(
        "http://test/v1/", "m", key, transport=httpx.MockTransport(handler)
    )
    return asyncio.run(provider.complete([Message("user", "Hi")])).text


@pytest.mark.parametrize(("key", "header"), [(None, None), (KEY, f"Bearer {KEY}")])
def test_request_and_answer(key: str | None, header: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://test/v1/chat/completions"
        assert request.headers.get("Authorization") == header
        assert json.loads(request.content) == {
            "model": "m",
            "messages": [{"role": "user", "content": "Hi"}],
        }
        return httpx.Response(200, json=ANSWER)

    assert ask(handler, key) == "Hello!"


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(404, json={"error": {"message": "no model"}}), "404: no model"),
        (httpx.Response(500, text="broken"), "500: broken"),
        (httpx.Response(502), "502: Bad Gateway"),
        (httpx.Response(302, headers={"Location": "http://other"}), "302"),
        (httpx.Response(200, text="not json"), "did not contain an answer"),
        (httpx.Response(200, json={"choices": []}), "did not contain an answer"),
        (
            httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
            "did not contain an answer",
        ),
    ],
)
def test_bad_response(response: httpx.Response, expected: str) -> None:
    with pytest.raises(ProviderError, match=expected):
        ask(lambda request: response)


def test_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(ProviderError, match="http://test/v1.*connection refused"):
        ask(handler)


def test_timeout_covers_the_whole_request() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        return httpx.Response(200, json=ANSWER)

    provider = OpenAIProvider(
        "http://test", "m", timeout=0.01, transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderError, match="did not answer within"):
        asyncio.run(provider.complete([Message("user", "Hi")]))


@pytest.mark.parametrize("url", ["localhost:11434/v1", "http://test:port"])
def test_invalid_url(url: str) -> None:
    with pytest.raises(ProviderError, match="failed"):
        asyncio.run(OpenAIProvider(url, "m").complete([Message("user", "Hi")]))


def test_key_is_removed_from_errors() -> None:
    with pytest.raises(ProviderError) as error:
        ask(lambda request: httpx.Response(401, text=f"bad key {KEY}"), KEY)
    assert str(error.value) == "The API returned HTTP 401: bad key [API key]"
