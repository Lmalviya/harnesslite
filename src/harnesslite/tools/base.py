"""What all tools share."""

from pathlib import Path
from typing import Annotated, Any, Protocol, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    WithJsonSchema,
    model_validator,
)

from harnesslite.paths import ProjectPaths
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


def existing_path(paths: ProjectPaths, name: str) -> Path:
    """Check the path again just before use, and return where it really leads."""
    check = paths.check(name)
    if check.status != "ok":
        raise ToolError("The path changed after it was checked.")
    try:
        check.real.stat()  # unlike exists(), always reports a folder it cannot enter
    except (FileNotFoundError, NotADirectoryError):
        raise ToolError(f"{name} does not exist.") from None
    except OSError as error:
        raise ToolError(f"{name} cannot be read: {error.strerror}") from None
    return check.real


# An optional number, counted from 1. The explicit schema avoids a union of integer
# and null, and the factory keeps a null default out of it.
OptionalCount = Annotated[
    int | None,
    Field(default_factory=lambda: None, ge=1),
    WithJsonSchema({"type": "integer", "minimum": 1}),
]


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
