"""Takes a tool call from the model's request to a result. The only way to run a tool.

Also records the facts for the final report.
"""

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace

from harnesslite.permissions import TOOL_RULES, Permissions
from harnesslite.tools import PreparedCall, Tool, ToolError
from harnesslite.types import (
    Denial,
    Facts,
    Preview,
    ToolCall,
    ToolResult,
    ToolSpec,
)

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
        self.facts = Facts()

    def tool_specs(self) -> list[ToolSpec]:
        return [tool.spec for tool in self._tools.values()]

    async def execute(self, call: ToolCall) -> ToolResult:
        try:
            return await self._run_if_permitted(self._validate(call))
        except ToolError as error:
            return ToolResult(f"Error: {error}", is_error=True)
        except Exception as error:  # a bug in a tool must not end the run
            reason = type(error).__name__
            return ToolResult(f"Error: the tool failed ({reason}).", is_error=True)

    def _validate(self, call: ToolCall) -> PreparedCall:
        tool = self._tools.get(call.name)
        if tool is None:
            names = ", ".join(self._tools)
            raise ToolError(f"Unknown tool {call.name!r}. Available tools: {names}.")
        try:
            args = json.loads(call.arguments)
        except json.JSONDecodeError as error:
            raise ToolError(f"The arguments are not valid JSON: {error}") from None
        return tool.validate(args)

    async def _run_if_permitted(self, prepared: PreparedCall) -> ToolResult:
        request = prepared.request
        decision = self._permissions.decide(request)
        if decision.kind == "deny":
            # repr shows control characters instead of sending them to the terminal.
            self._notify(
                f"Blocked {request.tool} on {request.target!r}: {decision.reason}"
            )
            self._record_denial(
                Denial(request.tool, request.target, "rule", decision.reason)
            )
            return ToolResult(decision.reason, is_error=True)
        preview = None
        if decision.kind == "ask":
            preview = prepared.preview()
            if not await self._approve(preview):
                self._record_denial(Denial(request.tool, request.target, "user"))
                return ToolResult(REJECTED, is_error=True)
        result = await prepared.run(preview)
        if _is_change(request.tool) and not result.is_error:
            self._record_changed_file(request.target)
        return result

    def _record_changed_file(self, path: str) -> None:
        if path in self.facts.files_changed:
            return
        files = (*self.facts.files_changed, path)
        self.facts = replace(self.facts, files_changed=files)

    def _record_denial(self, denial: Denial) -> None:
        if _is_change(denial.tool):
            denials = (*self.facts.denials, denial)
            self.facts = replace(self.facts, denials=denials)


def _is_change(tool: str) -> bool:
    # A tool without a rule counts too, so that it cannot be missing from the report.
    return TOOL_RULES.get(tool) != "allow"
