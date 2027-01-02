"""Command-line entry point. Connects the other modules."""

import argparse
import asyncio
import io
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from prompt_toolkit import PromptSession

from harnesslite.agent import Agent
from harnesslite.config import Config, ConfigError, Flags, load, positive_int
from harnesslite.executor import Executor
from harnesslite.paths import IgnoreFileError, ProjectPaths, check_start_dir
from harnesslite.permissions import Permissions
from harnesslite.provider import OpenAIProvider, Provider
from harnesslite.report import make_exact, make_visible, render
from harnesslite.tools import build_tools
from harnesslite.types import Facts, Limits, Outcome, Preview, ProviderError

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_TURN_LIMIT = 3
EXIT_INTERRUPTED = 130

NOTHING_DONE = "No files changed, no commands run."

Show = Callable[[str, TextIO], None]  # prints without the key


def open_provider(config: Config) -> Provider:
    return OpenAIProvider(config.api_url, config.model, config.api_key)


async def ask_user() -> bool:
    """Ask for the whole word, so that a stray key cannot approve anything."""
    session: PromptSession[str] = PromptSession()
    try:
        answer = await session.prompt_async('Type "yes" to approve: ')
    except EOFError:
        return False
    return answer.strip().lower() == "yes"


def run(
    argv: Sequence[str],
    env: Mapping[str, str],
    make_provider: Callable[[Config], Provider] = open_provider,
    ask: Callable[[], Awaitable[bool]] | None = None,
) -> int:
    """Run one prompt and return the exit code. Without ask, no user is present."""
    args = _parser().parse_args(argv)
    key = env.get("HARNESSLITE_API_KEY", "").strip()

    def show(text: str, stream: TextIO) -> None:
        text = text.replace(key, "[API key]") if key else text
        print(make_visible(text), file=stream)

    async def approve(preview: Preview) -> bool:
        # Not stderr, which may be redirected while a user is present.
        show(make_exact(preview.text), sys.stdout)
        return ask is not None and await ask()

    try:
        cwd = Path.cwd()
        problem = check_start_dir(cwd, Path.home())
    except (OSError, RuntimeError) as error:
        show(f"Error: cannot check the current and home folders: {error}", sys.stderr)
        return EXIT_FAILURE
    if problem:
        show(f"Error: harnesslite cannot start here. {problem}", sys.stderr)
        return EXIT_FAILURE
    try:
        config = load(Flags(args.api_url, args.model, args.max_turns), env)
        paths = ProjectPaths(cwd)
        executor = Executor(
            build_tools(paths, Limits()),
            Permissions(paths, user_present=ask is not None),
            notify=lambda text: show(text, sys.stderr),
            approve=approve,
        )
        agent = Agent(make_provider(config), executor, config.max_turns)
        outcome = _work(agent, executor, args.prompt, show)
    except (ConfigError, IgnoreFileError, ProviderError) as error:
        show(f"Error: {error}", sys.stderr)
        return EXIT_FAILURE
    except KeyboardInterrupt:
        show("Interrupted.", sys.stderr)
        return EXIT_INTERRUPTED
    return _finish(outcome, config.max_turns, show)


def main() -> None:
    # Redirected output on Windows otherwise uses an encoding without emoji.
    # "replace" covers broken characters that even UTF-8 cannot represent.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    user_present = _is_terminal(sys.stdin) and _is_terminal(sys.stdout)
    ask = ask_user if user_present else None
    sys.exit(run(sys.argv[1:], os.environ, ask=ask))


def _is_terminal(stream: TextIO | None) -> bool:
    # Python sets a stream to None if it was closed before the start.
    return stream is not None and stream.isatty()


def _work(agent: Agent, executor: Executor, prompt: str, show: Show) -> Outcome:
    """Run the prompt and show what happened, even if an error ends the run."""
    outcome = Outcome(finished=False)
    try:
        outcome = asyncio.run(agent.run(prompt))
    finally:
        _show_result(executor.facts, outcome, show)
    return outcome


def _show_result(facts: Facts, outcome: Outcome, show: Show) -> None:
    if facts != Facts():
        show(render(facts, outcome), sys.stdout)
        return
    if outcome.text:
        show(outcome.text, sys.stdout)
    # Not stdout, so that a saved answer holds only the answer.
    show(NOTHING_DONE, sys.stderr)


def _finish(outcome: Outcome, max_turns: int, show: Show) -> int:
    """Warn about an incomplete answer and return the exit code."""
    if not outcome.finished:
        show(f"Stopped: reached the limit of {max_turns} turns.", sys.stderr)
        return EXIT_TURN_LIMIT
    if outcome.cut_off:
        show("Warning: the model reached its output limit mid-answer.", sys.stderr)
    return EXIT_OK


def _turns(text: str) -> int:
    try:
        return positive_int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harnesslite",
        description="Ask a model about the project in this folder.",
        epilog="Set HARNESSLITE_API_KEY if the API needs a key.",
        allow_abbrev=False,
    )
    parser.add_argument("--api-url", help="API URL (or HARNESSLITE_API_URL)")
    parser.add_argument("--model", help="model name (or HARNESSLITE_MODEL)")
    parser.add_argument(
        "--max-turns", type=_turns, help="turn limit (or HARNESSLITE_MAX_TURNS)"
    )
    parser.add_argument("-p", dest="prompt", metavar="PROMPT", required=True)
    return parser
