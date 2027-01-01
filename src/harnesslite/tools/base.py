"""What all tools share."""

from typing import Any, Protocol, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from harnesslite.types import ToolRequest, ToolResult, ToolSpec


class ToolError(Exception):
    """A call cannot be completed. The message is sent to the model."""


class PreparedCall(Protocol):
    """A call with valid arguments that has not run yet."""

    request: ToolRequest

    async def run(self) -> ToolResult: ...


class Tool(Protocol):
    spec: ToolSpec

    def validate(self, args: object) -> PreparedCall:
        """Check the arguments without touching the disk."""
        ...


class Arguments(BaseModel):
    """Base for the arguments of one tool. Gives its schema and validation."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _null_means_omitted(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {name: value for name, value in data.items() if value is not None}
        return data

    @classmethod
    def parse(cls, args: object) -> Self:
        try:
            return cls.model_validate(args)
        except ValidationError as error:
            problems = [
                f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}"
                for e in error.errors()
            ]
            raise ToolError("\n".join(problems)) from None
