"""The tool that runs commands. Until running is added, every command is denied."""

from dataclasses import dataclass
from typing import Annotated

from pydantic import Field, WithJsonSchema

from harnesslite.tools.base import Arguments, PreparedCall, ToolError
from harnesslite.types import Limits, Preview, ToolRequest, ToolResult, ToolSpec

# The range is checked by the tool, because it depends on the limits.
Seconds = Annotated[
    int | None,
    Field(default_factory=lambda: None),
    WithJsonSchema({"type": "integer"}),
]


class BashArguments(Arguments):
    command: str = Field(description="The command, in bash syntax on every system")
    timeout: Seconds = Field(
        description="Time limit in seconds, at most 600. Omit for 120"
    )


class Bash:
    def __init__(self, limits: Limits) -> None:
        self._limits = limits
        self.spec = ToolSpec(
            "bash",
            "Run a command in the project folder. The user must approve it. "
            "Each command starts in the project folder. Use cd only once, at the "
            'start, as in "cd folder && ...".',
            BashArguments.model_json_schema(),
        )

    def validate(self, args: object) -> PreparedCall:
        arguments = BashArguments.parse(args)
        if not arguments.command.strip():
            raise ToolError("command: must not be empty")
        longest = self._limits.command_max_seconds
        if arguments.timeout is not None and not 1 <= arguments.timeout <= longest:
            raise ToolError(f"timeout: must be from 1 to {longest} seconds")
        return _PreparedCommand(ToolRequest(self.spec.name, arguments.command))


@dataclass
class _PreparedCommand(PreparedCall):
    request: ToolRequest

    async def run(self, preview: Preview | None) -> ToolResult:
        raise ToolError("Commands cannot run yet.")
