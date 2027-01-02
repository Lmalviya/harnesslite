import io
import json
import sys
from pathlib import Path

import pytest

from harnesslite import cli
from harnesslite.cli import run
from harnesslite.provider import FakeProvider
from harnesslite.types import (
    Message,
    ModelResponse,
    ProviderError,
    ToolCall,
    ToolSpec,
)

ARGS = ["--api-url", "http://test", "--model", "m", "-p", "Say hello"]
KEY = "sk-secret"


def test_prints_answer(capsys: pytest.CaptureFixture[str]) -> None:
    provider = FakeProvider("Hello!")
    assert run(ARGS, {}, lambda config: provider) == 0
    output = capsys.readouterr()
    assert (output.out, output.err) == ("Hello!\n", "")
    system, user = provider.requests[0]
    assert system.role == "system"
    assert user == Message("user", "Say hello")


def test_request_failure(capsys: pytest.CaptureFixture[str]) -> None:
    provider = FakeProvider(ProviderError("unreachable"))
    assert run(ARGS, {}, lambda config: provider) == 1
    output = capsys.readouterr()
    assert (output.out, output.err) == ("", "Error: unreachable\n")


def test_missing_setting(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["-p", "Hi"], {}) == 1
    assert "HARNESSLITE_API_URL" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [[], [*ARGS, "--api-key", KEY], [*ARGS, "--nope"], [*ARGS, "--max-turns", "0"]],
)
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


def test_key_with_a_line_break_stops_the_start(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """C73"""
    provider = FakeProvider("Hi")
    env = {"HARNESSLITE_API_KEY": f"{KEY}\nsk-second"}
    assert run(ARGS, env, lambda config: provider) == 1
    assert not provider.requests
    output = capsys.readouterr()
    assert "HARNESSLITE_API_KEY" in output.err
    assert "sk-" not in output.out + output.err


def test_interrupt() -> None:
    class Interrupted:
        async def complete(
            self, messages: list[Message], tools: list[ToolSpec]
        ) -> ModelResponse:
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


def read(path: str, id: str = "1") -> ToolCall:
    return ToolCall(id, "read_file", json.dumps({"path": path}))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_reads_a_file_then_answers(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "README.md").write_text("About cats")
    provider = FakeProvider([read("README.md")], "It is about cats.")
    assert run(ARGS, {}, lambda config: provider) == 0
    assert provider.requests[1][-2:] == [
        Message("assistant", "", (read("README.md"),)),
        Message("tool", "About cats", tool_call_id="1"),
    ]
    output = capsys.readouterr()
    assert (output.out, output.err) == ("It is about cats.\n", "")


def test_hidden_file_is_blocked_and_the_run_continues(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C43, and separate results for the calls in one reply."""
    (project / ".env").write_text("PASSWORD=hunter2")
    (project / "a.txt").write_text("fine")
    provider = FakeProvider([read(".env"), read("a.txt", "2")], "It was blocked.")
    assert run(ARGS, {}, lambda config: provider) == 0
    assert provider.requests[1][-2:] == [
        Message("tool", "blocked by policy", tool_call_id="1"),
        Message("tool", "fine", tool_call_id="2"),
    ]
    assert "hunter2" not in repr(provider.requests)
    output = capsys.readouterr()
    assert output.out == "It was blocked.\n"
    assert output.err == "Blocked read_file on '.env': blocked by policy\n"


def test_lists_folders_without_a_prompt(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C32, C39, C44"""
    (project / "src").mkdir()
    (project / ".aws").mkdir()
    calls = [
        ToolCall(path, "list_directory", json.dumps({"path": path}))
        for path in (".", ".aws", "..")
    ]
    provider = FakeProvider(calls, "Done.")
    assert run(ARGS, {}, lambda config: provider) == 0
    assert [message.text for message in provider.requests[1][-3:]] == [
        "src/\n[Hidden items omitted: 1]",
        "blocked by policy",
        "blocked by policy: the path is outside the project",
    ]
    assert capsys.readouterr().err.count("Blocked list_directory") == 2


def test_ignored_file_is_blocked(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C50"""
    (project / ".harnessignore").write_text("private.txt")
    (project / "private.txt").write_text("hunter2")
    provider = FakeProvider([read("private.txt")], "It was blocked.")
    assert run(ARGS, {}, lambda config: provider) == 0
    assert provider.requests[1][-1].text == "blocked by policy"
    assert "Blocked read_file on 'private.txt'" in capsys.readouterr().err


def test_bad_ignore_file_stops_the_start(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".harnessignore").write_text("docs\\private.txt")
    provider = FakeProvider("Hi")
    assert run(ARGS, {}, lambda config: provider) == 1
    assert not provider.requests
    assert "Error: .harnessignore line 1: backslashes" in capsys.readouterr().err


@pytest.mark.parametrize(("flags", "turns"), [([], 50), (["--max-turns", "3"], 3)])
def test_turn_limit(
    flags: list[str], turns: int, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C8, C9, C11, and C80: calls that fail count as turns."""
    provider = FakeProvider([ToolCall("1", "no_such_tool", "{}")])
    assert run([*ARGS, *flags], {}, lambda config: provider) == 3
    assert len(provider.requests) == turns
    assert f"limit of {turns} turns" in capsys.readouterr().err


def test_refuses_to_start_in_home(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """C4"""
    monkeypatch.setattr(Path, "home", lambda: project)
    provider = FakeProvider("Hi")
    assert run(ARGS, {}, lambda config: provider) == 1
    assert not provider.requests
    assert "home folder" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["home", "cwd"])
def test_unknown_folder_is_a_clear_error(
    name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> Path:
        raise RuntimeError("no folder") if name == "home" else FileNotFoundError("gone")

    monkeypatch.setattr(Path, name, fail)
    assert run(ARGS, {}, lambda config: FakeProvider("Hi")) == 1
    assert "Error: cannot check" in capsys.readouterr().err


def test_control_characters_are_shown(capsys: pytest.CaptureFixture[str]) -> None:
    answer = "a\x1b[2J\u202eb\r\n\tc\rd é"
    assert run(ARGS, {}, lambda config: FakeProvider(answer)) == 0
    assert capsys.readouterr().out == "a\\x1b[2J\\u202eb\n\tc\\rd é\n"


class OneReply:
    def __init__(self, response: ModelResponse) -> None:
        self.response = response

    async def complete(
        self, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        return self.response


def test_turn_limit_shows_the_last_text(capsys: pytest.CaptureFixture[str]) -> None:
    provider = OneReply(ModelResponse("So far", (ToolCall("1", "nope", "{}"),)))
    assert run([*ARGS, "--max-turns", "1"], {}, lambda config: provider) == 3
    assert capsys.readouterr().out == "So far\n"


def test_key_is_not_printed_at_the_turn_limit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = OneReply(ModelResponse(f"It is {KEY}", (ToolCall("1", "nope", "{}"),)))
    env = {"HARNESSLITE_API_KEY": KEY}
    assert run([*ARGS, "--max-turns", "1"], env, lambda config: provider) == 3
    assert capsys.readouterr().out == "It is [API key]\n"


def test_cut_off_answer_gives_a_warning(capsys: pytest.CaptureFixture[str]) -> None:
    provider = OneReply(ModelResponse("Hel", cut_off=True))
    assert run(ARGS, {}, lambda config: provider) == 0
    output = capsys.readouterr()
    assert output.out == "Hel\n"
    assert "output limit" in output.err
