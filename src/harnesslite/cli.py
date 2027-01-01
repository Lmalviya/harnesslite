"""Command-line entry point. Connects the other modules."""

import argparse
import asyncio
import io
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import TextIO

from harnesslite.config import Config, ConfigError, Flags, load
from harnesslite.provider import OpenAIProvider, Provider
from harnesslite.types import Message, ProviderError

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INTERRUPTED = 130


def open_provider(config: Config) -> Provider:
    return OpenAIProvider(config.api_url, config.model, config.api_key)


def run(
    argv: Sequence[str],
    env: Mapping[str, str],
    make_provider: Callable[[Config], Provider] = open_provider,
) -> int:
    args = _parser().parse_args(argv)
    key = env.get("HARNESSLITE_API_KEY", "").strip()

    def show(text: str, stream: TextIO) -> None:
        print(text.replace(key, "[API key]") if key else text, file=stream)

    try:
        config = load(Flags(args.api_url, args.model), env)
        provider = make_provider(config)
        response = asyncio.run(provider.complete([Message("user", args.prompt)]))
    except (ConfigError, ProviderError) as error:
        show(f"Error: {error}", sys.stderr)
        return EXIT_FAILURE
    except KeyboardInterrupt:
        show("Interrupted.", sys.stderr)
        return EXIT_INTERRUPTED
    show(response.text, sys.stdout)
    return EXIT_OK


def main() -> None:
    # Redirected output on Windows otherwise uses an encoding without emoji.
    # "replace" covers broken characters that even UTF-8 cannot represent.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run(sys.argv[1:], os.environ))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harnesslite",
        description="Ask a model a question.",
        epilog="Set HARNESSLITE_API_KEY if the API needs a key.",
        allow_abbrev=False,
    )
    parser.add_argument("--api-url", help="API URL (or HARNESSLITE_API_URL)")
    parser.add_argument("--model", help="model name (or HARNESSLITE_MODEL)")
    parser.add_argument("-p", dest="prompt", metavar="PROMPT", required=True)
    return parser
