import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from harnesslite.provider import OpenAIProvider
from harnesslite.types import Message, ModelResponse, ProviderError, ToolCall, ToolSpec

KEY = "sk-secret"
ANSWER = {"choices": [{"message": {"role": "assistant", "content": "Hello!"}}]}


def ask(
    handler: Callable[[httpx.Request], httpx.Response], key: str | None = None
) -> str:
    provider = OpenAIProvider(
        "http://test/v1/", "m", key, transport=httpx.MockTransport(handler)
    )
    return asyncio.run(provider.complete([Message("user", "Hi")], [])).text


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
        (httpx.Response(200, text="not json"), "not in the expected format"),
        (httpx.Response(200, json={"choices": []}), "not in the expected format"),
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

    with pytest.raises(ProviderError, match=r"http://test/v1.*connection refused"):
        ask(handler)


def test_timeout_covers_the_whole_request() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        return httpx.Response(200, json=ANSWER)

    provider = OpenAIProvider(
        "http://test", "m", timeout=0.01, transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderError, match="did not answer within"):
        asyncio.run(provider.complete([Message("user", "Hi")], []))


@pytest.mark.parametrize("url", ["localhost:11434/v1", "http://test:port"])
def test_invalid_url(url: str) -> None:
    with pytest.raises(ProviderError, match="failed"):
        asyncio.run(OpenAIProvider(url, "m").complete([Message("user", "Hi")], []))


def test_key_is_removed_from_errors() -> None:
    with pytest.raises(ProviderError) as error:
        ask(lambda request: httpx.Response(401, text=f"bad key {KEY}"), KEY)
    assert str(error.value) == "The API returned HTTP 401: bad key [API key]"


def test_tools_are_sent_and_calls_are_read() -> None:
    function = {"name": "read_file", "arguments": "{broken"}
    sent_call = {"id": "1", "type": "function", "function": function}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["tools"] == [
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Reads",
                    "parameters": {"type": "object"},
                },
            }
        ]
        assert body["messages"] == [
            {"role": "assistant", "content": "", "tool_calls": [sent_call]},
            {"role": "tool", "content": "text", "tool_call_id": "1"},
        ]
        message = {"content": None, "tool_calls": [sent_call]}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    call = ToolCall("1", "read_file", "{broken")
    provider = OpenAIProvider(
        "http://test", "m", transport=httpx.MockTransport(handler)
    )
    history = [
        Message("assistant", "", (call,)),
        Message("tool", "text", tool_call_id="1"),
    ]
    tools = [ToolSpec("read_file", "Reads", {"type": "object"})]
    response = asyncio.run(provider.complete(history, tools))
    assert response == ModelResponse("", (call,))


def reply(choice: dict[str, object]) -> ModelResponse:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"choices": [choice]})
    )
    provider = OpenAIProvider("http://test", "m", transport=transport)
    return asyncio.run(provider.complete([Message("user", "Hi")], []))


@pytest.mark.parametrize(
    ("call", "name", "arguments"),
    [
        ({}, "unknown", "{}"),
        ("text", "unknown", "{}"),
        ({"id": "1", "function": {"name": "f", "arguments": None}}, "f", "{}"),
        ({"function": {"name": "f", "arguments": {"a": 1}}}, "f", '{"a": 1}'),
    ],
)
def test_malformed_call_is_kept_for_the_executor(
    call: object, name: str, arguments: str
) -> None:
    """C80"""
    (parsed,) = reply({"message": {"content": "", "tool_calls": [call]}}).tool_calls
    assert parsed.id
    assert (parsed.name, parsed.arguments) == (name, arguments)


@pytest.mark.parametrize(("reason", "cut_off"), [("stop", False), ("length", True)])
def test_cut_off_answer(reason: str, cut_off: bool) -> None:
    choice: dict[str, object] = {
        "message": {"content": "Hel"},
        "finish_reason": reason,
    }
    assert reply(choice) == ModelResponse("Hel", cut_off=cut_off)


def test_text_that_utf8_cannot_represent_is_still_sent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["messages"][0]["content"] == "a?é"
        return httpx.Response(200, json=ANSWER)

    provider = OpenAIProvider(
        "http://test", "m", transport=httpx.MockTransport(handler)
    )
    asyncio.run(provider.complete([Message("tool", "a\ud800é")], []))
