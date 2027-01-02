import asyncio
import io
import json
import sys
from pathlib import Path

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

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
NOTHING_DONE = "No files changed, no commands run.\n"


def test_prints_answer(capsys: pytest.CaptureFixture[str]) -> None:
    provider = FakeProvider("Hello!")
    assert run(ARGS, {}, lambda config: provider) == 0
    output = capsys.readouterr()
    assert (output.out, output.err) == ("Hello!\n", NOTHING_DONE)
    system, user = provider.requests[0]
    assert system.role == "system"
    assert user == Message("user", "Say hello")


def test_request_failure(capsys: pytest.CaptureFixture[str]) -> None:
    provider = FakeProvider(ProviderError("unreachable"))
    assert run(ARGS, {}, lambda config: provider) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == f"{NOTHING_DONE}Error: unreachable\n"


def test_missing_bash_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """C1, C3"""
    monkeypatch.setattr(cli, "find_bash", lambda: None)
    provider = FakeProvider("Hi")
    assert run(ARGS, {}, lambda config: provider) == 1
    assert not provider.requests
    error = capsys.readouterr().err
    assert ("Git Bash" if sys.platform == "win32" else "bash") in error
    assert "is required" in error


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
        (ProviderError("Ungültig 👋"), "stderr", f"{NOTHING_DONE}Error: Ungültig 👋"),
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
    printed = raw[stream].getvalue().decode("utf-8").replace("\r\n", "\n")
    assert printed.strip() == expected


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
    assert (output.out, output.err) == ("It is about cats.\n", NOTHING_DONE)


def test_hidden_file_is_blocked_and_the_run_continues(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C43, C84, and separate results for the calls in one reply."""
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
    notice = "Blocked read_file on '.env': blocked by policy\n"
    assert output.err == notice + NOTHING_DONE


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


def write(path: str, content: str) -> ToolCall:
    arguments = json.dumps({"path": path, "content": content})
    return ToolCall("1", "write_file", arguments)


async def say_yes() -> bool:
    return True


async def say_no() -> bool:
    return False


def test_approved_file_is_created(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C22, C33"""
    provider = FakeProvider([write("hello.txt", "one\r\ntwo")], "Done.")
    assert run(ARGS, {}, lambda config: provider, say_yes) == 0
    assert (project / "hello.txt").read_bytes() == b"one\r\ntwo"
    output = capsys.readouterr()
    assert "'hello.txt'" in output.out
    assert "\n+one\n+two\n" in output.out


def test_diff_is_shown_before_the_question(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C33"""
    shown_when_asked: list[str] = []

    async def record_then_reject() -> bool:
        shown_when_asked.append(capsys.readouterr().out)
        return False

    provider = FakeProvider([write("hello.txt", "text")], "Fine.")
    run(ARGS, {}, lambda config: provider, record_then_reject)
    assert len(shown_when_asked) == 1
    assert "+text\n" in shown_when_asked[0]


def test_rejected_file_is_not_created(project: Path) -> None:
    """C35"""
    provider = FakeProvider([write("new/hello.txt", "text")], "Fine.")
    assert run(ARGS, {}, lambda config: provider, say_no) == 0
    assert not list(project.iterdir())
    assert "The user rejected this" in provider.requests[1][-1].text


def test_without_a_user_nothing_is_created(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C38"""
    provider = FakeProvider([write("hello.txt", "text")], "It was denied.")
    assert run(ARGS, {}, lambda config: provider) == 0
    assert not list(project.iterdir())
    assert "no user is present" in provider.requests[1][-1].text
    assert "Blocked write_file on 'hello.txt'" in capsys.readouterr().err


def test_control_characters_in_a_new_file_are_shown(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C92"""
    provider = FakeProvider([write("a.txt", "a\x1b[2Jb\rc")], "Done.")
    run(ARGS, {}, lambda config: provider, say_no)
    assert "+a\\x1b[2Jb\\rc\n" in capsys.readouterr().out


def test_invisible_characters_are_shown_only_in_the_prompt(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C33, C92"""
    provider = FakeProvider([write("a.txt", "a\u200bb\u00a0é漢😀\tc")], "x\u200dy")
    run(ARGS, {}, lambda config: provider, say_no)
    output = capsys.readouterr().out
    assert "+a\\u200bb\\xa0é漢😀\tc\n" in output
    assert "x\u200dy" in output


def test_carriage_return_at_the_end_of_a_new_file_is_shown(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C22, C92"""
    provider = FakeProvider([write("a.txt", "one\r\ntwo\r")], "Done.")
    run(ARGS, {}, lambda config: provider, say_no)
    assert "+one\n+two\\r\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("keys", "approved"),
    [
        *(("yes\r", True), (" YES \r", True)),
        *(("y\r", False), ("no\r", False), ("\r", False), ("\x04", False)),
    ],
)
def test_only_yes_approves(keys: str, approved: bool) -> None:
    with (
        create_pipe_input() as keyboard,
        create_app_session(input=keyboard, output=DummyOutput()),
    ):
        keyboard.send_text(keys)
        assert asyncio.run(cli.ask_user()) is approved


def test_interrupt_at_the_prompt(project: Path) -> None:
    provider = FakeProvider([write("hello.txt", "text")])
    with (
        create_pipe_input() as keyboard,
        create_app_session(input=keyboard, output=DummyOutput()),
    ):
        keyboard.send_text("\x03")
        assert run(ARGS, {}, lambda config: provider, cli.ask_user) == 130
    assert not list(project.iterdir())


class FakeStream(io.TextIOWrapper):
    def __init__(self, terminal: bool) -> None:
        super().__init__(io.BytesIO(), encoding="utf-8")
        self._terminal = terminal

    def isatty(self) -> bool:
        return self._terminal


@pytest.mark.parametrize(
    ("input_terminal", "output_terminal", "asked"),
    [(True, True, True), (True, False, False), (False, True, False)],
)
def test_asks_only_if_input_and_output_are_terminals(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    input_terminal: bool,
    output_terminal: bool,
    asked: bool,
) -> None:
    """C38"""
    provider = FakeProvider([write("hello.txt", "text")], "Done.")
    monkeypatch.setattr(sys, "stdin", FakeStream(input_terminal))
    monkeypatch.setattr(sys, "stdout", FakeStream(output_terminal))
    monkeypatch.setattr(sys, "argv", ["harnesslite", *ARGS])
    monkeypatch.setattr(cli, "OpenAIProvider", lambda *args: provider)
    monkeypatch.setattr(cli, "ask_user", say_yes)
    with pytest.raises(SystemExit):
        cli.main()
    assert (project / "hello.txt").exists() is asked


@pytest.mark.parametrize("closed", ["stdin", "stdout"])
def test_closed_input_or_output_means_no_user(
    project: Path, monkeypatch: pytest.MonkeyPatch, closed: str
) -> None:
    """C38"""
    provider = FakeProvider([write("hello.txt", "text")], "Done.")
    monkeypatch.setattr(sys, "stdin", FakeStream(terminal=True))
    monkeypatch.setattr(sys, "stdout", FakeStream(terminal=True))
    monkeypatch.setattr(sys, closed, None)  # what Python does for a closed stream
    monkeypatch.setattr(sys, "argv", ["harnesslite", *ARGS])
    monkeypatch.setattr(cli, "OpenAIProvider", lambda *args: provider)
    monkeypatch.setattr(cli, "ask_user", say_yes)
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 0
    assert not list(project.iterdir())


def test_model_is_asked_for_claims() -> None:
    """C88"""
    provider = FakeProvider("Hi")
    run(ARGS, {}, lambda config: provider)
    instructions = provider.requests[0][0].text
    assert "what you did" in instructions
    assert "what you did not verify" in instructions
    assert '"do X, expect Y"' in instructions


def test_model_is_told_what_it_may_do_after_a_block() -> None:
    provider = FakeProvider("Hi")
    run(ARGS, {}, lambda config: provider)
    instructions = provider.requests[0][0].text
    assert "do not try to get around it" in instructions
    assert "Do only what the result itself suggests" in instructions


def test_claimed_change_does_not_give_a_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """C84"""
    assert run(ARGS, {}, lambda config: FakeProvider("I changed a.py.")) == 0
    output = capsys.readouterr()
    assert (output.out, output.err) == ("I changed a.py.\n", NOTHING_DONE)


def test_report_separates_facts_from_claims(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C86, and the changed file of C83"""
    provider = FakeProvider([write("b.py", "text")], "I changed a.py.")
    assert run(ARGS, {}, lambda config: provider, say_yes) == 0
    output = capsys.readouterr()
    assert output.out.endswith(
        "Facts, recorded by harnesslite:\n"
        "  Files changed: 'b.py'\n"
        "Claims, written by the model and not checked:\n"
        "  | I changed a.py.\n"
    )
    assert output.err == ""


def test_report_lists_denied_changes(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C7, C85"""
    calls = [write("a.txt", "text"), write(".env", "text")]
    provider = FakeProvider(calls, "Both were denied.")
    assert run(ARGS, {}, lambda config: provider, say_no) == 0
    output = capsys.readouterr()
    assert (
        "  Files changed: none\n"
        "  Denied by the user: write_file on 'a.txt'\n"
        "  Denied by a rule: write_file on '.env' (blocked by policy)\n"
    ) in output.out
    assert NOTHING_DONE not in output.err


def test_report_lists_a_blocked_command(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C53, and the command of C85"""
    call = ToolCall("1", "bash", json.dumps({"command": "cat .env"}))
    provider = FakeProvider([call], "It was blocked.")
    assert run(ARGS, {}, lambda config: provider, say_yes) == 0
    assert provider.requests[1][-1].text == "blocked by policy"
    output = capsys.readouterr()
    assert output.err == "Blocked bash on 'cat .env': blocked by policy\n"
    assert (
        "  Files changed: none\n"
        "  Denied by a rule: bash on 'cat .env' (blocked by policy)\n"
    ) in output.out


def test_failed_change_is_not_a_fact(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    async def create_then_approve() -> bool:
        (project / "a.txt").write_text("mine")
        return True

    provider = FakeProvider([write("a.txt", "text")], "Done.")
    assert run(ARGS, {}, lambda config: provider, create_then_approve) == 0
    output = capsys.readouterr()
    assert "Facts" not in output.out
    assert output.err == NOTHING_DONE


def test_report_at_the_turn_limit(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C89"""
    reply = ModelResponse("Next I will edit b.txt", (write("a.txt", "text"),))
    argv = [*ARGS, "--max-turns", "1"]
    assert run(argv, {}, lambda config: OneReply(reply), say_yes) == 3
    output = capsys.readouterr()
    assert "  Files changed: 'a.txt'\n" in output.out
    assert "The model provided no claims." in output.out
    assert "Next I will" not in output.out


@pytest.mark.parametrize(
    ("problem", "exit_code", "message"),
    [
        (ProviderError("unreachable"), 1, "Error: unreachable\n"),
        (KeyboardInterrupt(), 130, "Interrupted.\n"),
    ],
)
def test_report_when_the_run_stops_early(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    problem: BaseException,
    exit_code: int,
    message: str,
) -> None:
    class StopsAfterOneReply:
        async def complete(
            self, messages: list[Message], tools: list[ToolSpec]
        ) -> ModelResponse:
            if messages[-1].role == "tool":
                raise problem
            return ModelResponse("", (write("a.txt", "text"),))

    code = run(ARGS, {}, lambda config: StopsAfterOneReply(), say_yes)
    assert code == exit_code
    output = capsys.readouterr()
    assert "  Files changed: 'a.txt'\n" in output.out
    assert "The model provided no claims." in output.out
    assert output.err == message


def test_key_is_not_printed_in_the_report(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = FakeProvider([write(f"{KEY}.txt", "text")], f"It is {KEY}")
    run(ARGS, {"HARNESSLITE_API_KEY": KEY}, lambda config: provider, say_yes)
    output = capsys.readouterr()
    assert KEY not in output.out + output.err
    assert "  Files changed: '[API key].txt'\n" in output.out
    assert "  | It is [API key]\n" in output.out
