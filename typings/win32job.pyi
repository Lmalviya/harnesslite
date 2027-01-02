# The parts of win32job that we use. types-pywin32 wrongly says that
# CreateJobObject returns None. Delete this folder once that is fixed.
from collections.abc import Callable
from typing import Any

from _win32typing import PyHANDLE

JobObjectExtendedLimitInformation: int
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: int

CreateJobObject: Callable[[None, str], PyHANDLE]
AssignProcessToJobObject: Callable[[PyHANDLE, int], None]
TerminateJobObject: Callable[[PyHANDLE, int], None]
QueryInformationJobObject: Callable[[PyHANDLE, int], dict[str, Any]]
SetInformationJobObject: Callable[[PyHANDLE, int, dict[str, Any]], None]
