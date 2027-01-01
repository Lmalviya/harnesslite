"""Data passed between modules. No behavior."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    text: str


@dataclass(frozen=True)
class ModelResponse:
    text: str


class ProviderError(Exception):
    """A model request failed. The message is safe to show to the user."""
