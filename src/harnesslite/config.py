"""Settings from flags and environment variables."""

from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_MAX_TURNS = 50


@dataclass(frozen=True)
class Flags:
    api_url: str | None = None
    model: str | None = None
    max_turns: int | None = None


@dataclass(frozen=True)
class Config:
    api_url: str
    model: str
    api_key: str | None = field(default=None, repr=False)
    max_turns: int = DEFAULT_MAX_TURNS


class ConfigError(Exception):
    """A setting is missing or invalid."""


def load(flags: Flags, env: Mapping[str, str]) -> Config:
    api_url = flags.api_url or env.get("HARNESSLITE_API_URL")
    model = flags.model or env.get("HARNESSLITE_MODEL")
    if not api_url:
        raise ConfigError("No API URL set. Use --api-url or HARNESSLITE_API_URL.")
    if not model:
        raise ConfigError("No model set. Use --model or HARNESSLITE_MODEL.")
    api_key = _api_key(env.get("HARNESSLITE_API_KEY", ""))
    max_turns = flags.max_turns or _max_turns(env.get("HARNESSLITE_MAX_TURNS"))
    return Config(api_url, model, api_key, max_turns)


def _api_key(text: str) -> str | None:
    key = text.strip()
    # An HTTP error would quote such a key in escaped form, which is not masked.
    if not (key.isascii() and key.isprintable()):
        raise ConfigError(
            "HARNESSLITE_API_KEY contains a line break or another character "
            "that a key cannot have. Copy the key again."
        )
    return key or None


def _max_turns(text: str | None) -> int:
    if not text:
        return DEFAULT_MAX_TURNS
    try:
        return positive_int(text)
    except ValueError as error:
        raise ConfigError(f"HARNESSLITE_MAX_TURNS {error}.") from None


def positive_int(text: str) -> int:
    if not text.strip().isdecimal() or int(text) == 0:
        raise ValueError("must be a whole number greater than 0")
    return int(text)
