"""Access to the model through the OpenAI-compatible API."""

import asyncio
from typing import Protocol

import httpx

from harnesslite.types import Message, ModelResponse, ProviderError

REQUEST_TIMEOUT = 300.0  # seconds, for the whole request


class Provider(Protocol):
    async def complete(self, messages: list[Message]) -> ModelResponse: ...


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

    async def complete(self, messages: list[Message]) -> ModelResponse:
        try:
            response = await self._post(messages)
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
        return ModelResponse(_answer_text(response))

    async def _post(self, messages: list[Message]) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        body = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.text} for m in messages],
        }
        # httpx timeouts apply to each read, so the overall limit is set here.
        async with (
            asyncio.timeout(self._timeout),
            httpx.AsyncClient(timeout=None, transport=self._transport) as client,
        ):
            return await client.post(self._url, headers=headers, json=body)

    def _without_key(self, text: str) -> str:
        return text.replace(self._api_key, "[API key]") if self._api_key else text


class FakeProvider:
    """Returns a fixed answer or raises a fixed error. For tests."""

    def __init__(self, result: str | ProviderError) -> None:
        self._result = result
        self.requests: list[list[Message]] = []

    async def complete(self, messages: list[Message]) -> ModelResponse:
        self.requests.append(list(messages))
        if isinstance(self._result, ProviderError):
            raise self._result
        return ModelResponse(self._result)


def _error_detail(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return response.text.strip() or response.reason_phrase


def _answer_text(response: httpx.Response) -> str:
    try:
        text = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        text = None
    if not isinstance(text, str) or not text.strip():
        raise ProviderError("The API reply did not contain an answer.")
    return text
