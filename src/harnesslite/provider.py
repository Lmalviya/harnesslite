"""Access to the model through the OpenAI-compatible API."""

import asyncio
import json
from collections.abc import Sequence
from typing import Any, Protocol
from uuid import uuid4

import httpx

from harnesslite.types import (
    Message,
    ModelResponse,
    ProviderError,
    ToolCall,
    ToolSpec,
)

REQUEST_TIMEOUT = 300.0  # seconds, for the whole request


class Provider(Protocol):
    async def complete(
        self, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse: ...


class OpenAIProvider:
    def __init__(
        self,
        api_url: str,
        model: str,
        api_key: str | None = None,
        *,
        timeout: float = REQUEST_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = api_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._transport = transport

    async def complete(
        self, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        try:
            response = await self._post(messages, tools)
        except TimeoutError:
            raise ProviderError(
                f"The model did not answer within {self._timeout:g} seconds."
            ) from None
        except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as error:
            raise ProviderError(
                self._without_key(f"Request to {self._url} failed: {error}")
            ) from None

        if not response.is_success:
            raise ProviderError(
                self._without_key(
                    f"The API returned HTTP {response.status_code}: "
                    f"{_error_detail(response)}"
                )
            )
        return _parse_reply(response)

    async def _post(
        self, messages: list[Message], tools: list[ToolSpec]
    ) -> httpx.Response:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [_message_json(message) for message in messages],
        }
        if tools:
            body["tools"] = [_tool_json(tool) for tool in tools]
        # Text from a model can hold lone surrogates, which UTF-8 cannot represent.
        content = json.dumps(body, ensure_ascii=False).encode(errors="replace")
        # httpx timeouts apply to each read, so the overall limit is set here.
        async with (
            asyncio.timeout(self._timeout),
            httpx.AsyncClient(timeout=None, transport=self._transport) as client,
        ):
            return await client.post(self._url, headers=headers, content=content)

    def _without_key(self, text: str) -> str:
        return text.replace(self._api_key, "[API key]") if self._api_key else text


class FakeProvider:
    """Gives the scripted replies in order, then repeats the last. For tests."""

    def __init__(self, *replies: str | Sequence[ToolCall] | ProviderError) -> None:
        self._replies = replies
        self.requests: list[list[Message]] = []

    async def complete(
        self, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        reply = self._replies[min(len(self.requests), len(self._replies) - 1)]
        self.requests.append(list(messages))
        if isinstance(reply, ProviderError):
            raise reply
        if isinstance(reply, str):
            return ModelResponse(reply)
        return ModelResponse("", tuple(reply))


def _message_json(message: Message) -> dict[str, Any]:
    data: dict[str, Any] = {"role": message.role, "content": message.text}
    if message.tool_calls:
        data["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        data["tool_call_id"] = message.tool_call_id
    return data


def _tool_json(tool: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def _error_detail(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return response.text.strip() or response.reason_phrase


def _parse_reply(response: httpx.Response) -> ModelResponse:
    try:
        choice = response.json()["choices"][0]
        message = choice["message"]
        text = message.get("content")
        calls = tuple(_parse_call(call) for call in message.get("tool_calls") or ())
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError("The API reply was not in the expected format.") from None
    if not isinstance(text, str):
        text = ""
    if not text.strip() and not calls:
        raise ProviderError("The API reply did not contain an answer.")
    return ModelResponse(text, calls, choice.get("finish_reason") == "length")


def _parse_call(call: Any) -> ToolCall:
    """Read a call, filling gaps so that the executor can report them to the model."""
    call = call if isinstance(call, dict) else {}
    function = call.get("function")
    function = function if isinstance(function, dict) else {}
    id, name = call.get("id"), function.get("name")
    arguments = function.get("arguments")
    if arguments is None:
        arguments = "{}"
    elif not isinstance(arguments, str):
        arguments = json.dumps(arguments)
    return ToolCall(
        id if isinstance(id, str) and id else f"call_{uuid4().hex}",
        name if isinstance(name, str) and name else "unknown",
        arguments,
    )
