"""The loop between the model and the tools."""

from harnesslite.executor import Executor
from harnesslite.provider import Provider
from harnesslite.types import Message, Outcome

SYSTEM_PROMPT = """\
You are harnesslite, a coding agent working in the user's project folder.
Use the tools to look at files. Never guess or invent what a file contains.
When the user names a file, call read_file with its path, even if you expect \
it to be blocked. harnesslite decides what is allowed.
If a tool returns an error, correct the call or tell the user what went wrong.
If a result says "blocked by policy", do not try to get around it. Do only what \
the result itself suggests, or tell the user that access was blocked by policy.
When you have what you need, answer the user in plain text.
If you changed a file or ran a command, end your answer with what you did, what you \
did not verify, and checks for the user to do by hand, each in the form \
"do X, expect Y"."""


class Agent:
    def __init__(self, provider: Provider, executor: Executor, max_turns: int) -> None:
        self._provider = provider
        self._executor = executor
        self._max_turns = max_turns
        self._history = [Message("system", SYSTEM_PROMPT)]

    async def run(self, user_message: str) -> Outcome:
        self._history.append(Message("user", user_message))
        tools = self._executor.tool_specs()
        last_text = ""
        for _ in range(self._max_turns):
            response = await self._provider.complete(self._history, tools)
            self._history.append(
                Message("assistant", response.text, response.tool_calls)
            )
            if not response.tool_calls:
                return Outcome(True, response.text, response.cut_off)
            if response.text.strip():
                last_text = response.text
            for call in response.tool_calls:
                result = await self._executor.execute(call)
                self._history.append(Message("tool", result.text, tool_call_id=call.id))
        return Outcome(False, last_text)
