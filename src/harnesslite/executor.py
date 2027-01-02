"""Takes a tool call from the model's request to a result. The only way to run a tool.

No facts are recorded yet. They come with the final report.
"""

import json
from collections.abc import Awaitable, Callable, Sequence

from harnesslite.permissions import Permissions
from harnesslite.tools import Tool, ToolError
from harnesslite.types import Preview, ToolCall, ToolResult, ToolSpec

REJECTED = (
    "The user rejected this, so nothing was done. "
    "Do not try it again. Ask the user what they want instead."
)


class Executor:
    def __init__(
        self,
        tools: Sequence[Tool],
        permissions: Permissions,
        notify: Callable[[str], None],
        approve: Callable[[Preview], Awaitable[bool]],
    ) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._permissions = permissions
        self._notify = notify
        self._approve = approve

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
        if decision.kind == "deny":
            # repr shows control characters instead of sending them to the terminal.
            self._notify(
                f"Blocked {request.tool} on {request.path!r}: {decision.reason}"
            )
            return ToolResult(decision.reason, is_error=True)
        if decision.kind == "ask" and not await self._approve(prepared.preview()):
            return ToolResult(REJECTED, is_error=True)
        return await prepared.run()
