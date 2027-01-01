"""Settings from flags and environment variables."""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Flags:
    api_url: str | None = None
    model: str | None = None


@dataclass(frozen=True)
class Config:
    api_url: str
    model: str
    api_key: str | None = field(default=None, repr=False)


class ConfigError(Exception):
    """A setting is missing."""


def load(flags: Flags, env: Mapping[str, str]) -> Config:
    api_url = flags.api_url or env.get("HARNESSLITE_API_URL")
    model = flags.model or env.get("HARNESSLITE_MODEL")
    if not api_url:
        raise ConfigError("No API URL set. Use --api-url or HARNESSLITE_API_URL.")
    if not model:
        raise ConfigError("No model set. Use --model or HARNESSLITE_MODEL.")
    api_key = env.get("HARNESSLITE_API_KEY", "").strip() or None
    return Config(api_url, model, api_key)
