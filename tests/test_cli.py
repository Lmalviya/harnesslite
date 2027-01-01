import io
import sys

import pytest

from harnesslite import cli
from harnesslite.cli import run
from harnesslite.provider import FakeProvider
from harnesslite.types import Message, ModelResponse, ProviderError

ARGS = ["--api-url", "http://test", "--model", "m", "-p", "Say hello"]
KEY = "sk-secret"


def test_prints_answer(capsys: pytest.CaptureFixture[str]) -> None:
    provider = FakeProvider("Hello!")
    assert run(ARGS, {}, lambda config: provider) == 0
    output = capsys.readouterr()
    assert (output.out, output.err) == ("Hello!\n", "")
    assert provider.requests == [[Message("user", "Say hello")]]


def test_request_failure(capsys: pytest.CaptureFixture[str]) -> None:
    provider = FakeProvider(ProviderError("unreachable"))
    assert run(ARGS, {}, lambda config: provider) == 1
    output = capsys.readouterr()
    assert (output.out, output.err) == ("", "Error: unreachable\n")


def test_missing_setting(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["-p", "Hi"], {}) == 1
    assert "HARNESSLITE_API_URL" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], [*ARGS, "--api-key", KEY], [*ARGS, "--nope"]])
def test_usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as error:
        run(argv, {})
    assert error.value.code == 2


@pytest.mark.parametrize("result", [f"It is {KEY}", ProviderError(f"Bad key {KEY}")])
def test_key_is_never_printed(
    result: str | ProviderError, capsys: pytest.CaptureFixture[str]
) -> None:
    run(ARGS, {"HARNESSLITE_API_KEY": KEY}, lambda config: FakeProvider(result))
    output = capsys.readouterr()
    assert KEY not in output.out + output.err
    assert "[API key]" in output.out + output.err


def test_interrupt() -> None:
    class Interrupted:
        async def complete(self, messages: list[Message]) -> ModelResponse:
            raise KeyboardInterrupt

    assert run(ARGS, {}, lambda config: Interrupted()) == 130


@pytest.mark.parametrize(
    ("result", "stream", "expected"),
    [
        ("Hi 👋 नमस्ते", "stdout", "Hi 👋 नमस्ते"),
        (ProviderError("Ungültig 👋"), "stderr", "Error: Ungültig 👋"),
        ("broken \ud83d emoji", "stdout", "broken ? emoji"),
    ],
)
def test_output_is_utf8_when_redirected(
    result: str | ProviderError,
    stream: str,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = {"stdout": io.BytesIO(), "stderr": io.BytesIO()}
    for name, buffer in raw.items():
        # What Python uses for redirected output on Windows.
        monkeypatch.setattr(sys, name, io.TextIOWrapper(buffer, encoding="cp1252"))
    monkeypatch.setattr(sys, "argv", ["harnesslite", *ARGS])
    monkeypatch.setattr(cli, "OpenAIProvider", lambda *args: FakeProvider(result))

    with pytest.raises(SystemExit):
        cli.main()

    getattr(sys, stream).flush()
    assert raw[stream].getvalue().decode("utf-8").strip() == expected
