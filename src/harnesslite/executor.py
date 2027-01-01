"""Takes a tool call from the model's request to a result. The only way to run a tool.

No facts are recorded yet, because reading a file is not one of them.
"""

import json
from collections.abc import Callable, Sequence

from harnesslite.permissions import Permissions
from harnesslite.tools import Tool, ToolError
from harnesslite.types import ToolCall, ToolResult, ToolSpec


class Executor:
    def __init__(
        self,
        tools: Sequence[Tool],
        permissions: Permissions,
        notify: Callable[[str], None],
    ) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._permissions = permissions
        self._notify = notify

    def tool_specs(self) -> list[ToolSpec]:
        return [tool.spec for tool in self._tools.values()]

    async def execute(self, call: ToolCall) -> ToolResult:
        try:
            return await self._execute(call)
        except ToolError as error:
            return ToolResult(f"Error: {error}", is_error=True)
        except Exception as error:  # a bug in a tool must not end the run
            reason = type(error).__name__
            return ToolResult(f"Error: the tool failed ({reason}).", is_error=True)

    async def _execute(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            names = ", ".join(self._tools)
            raise ToolError(f"Unknown tool {call.name!r}. Available tools: {names}.")
        try:
            args = json.loads(call.arguments)
        except json.JSONDecodeError as error:
            raise ToolError(f"The arguments are not valid JSON: {error}") from None
        prepared = tool.validate(args)

        request = prepared.request
        decision = self._permissions.decide(request)
        if decision.kind != "allow":  # "ask" too, until there are approval prompts
            reason = decision.reason or "approval is not available"
            # repr shows control characters instead of sending them to the terminal.
            self._notify(f"Blocked {request.tool} on {request.path!r}: {reason}")
            return ToolResult(reason, is_error=True)
        return await prepared.run()
