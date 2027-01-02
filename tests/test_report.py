import pytest

from harnesslite.report import render
from harnesslite.types import Denial, Facts, Outcome

CHANGED = Facts(files_changed=("b.py",))


def claims(report: str) -> list[str]:
    """Return the lines after the heading of the claims."""
    lines = report.splitlines()
    return lines[lines.index("Claims, written by the model and not checked:") + 1 :]


def test_facts_come_before_claims() -> None:
    """C86"""
    answer = "I changed a.py.\nAll tests pass."
    assert render(CHANGED, Outcome(finished=True, text=answer)) == (
        "Facts, recorded by harnesslite:\n"
        "  Files changed: 'b.py'\n"
        "Claims, written by the model and not checked:\n"
        "  | I changed a.py.\n"
        "  | All tests pass."
    )


def test_denials_say_who_denied() -> None:
    """C85"""
    by_user = Denial("write_file", "a.txt", "user")
    by_rule = Denial("write_file", ".env", "rule", "blocked by policy")
    report = render(Facts(denials=(by_user, by_rule)), Outcome(finished=True))
    assert report.splitlines()[:4] == [
        "Facts, recorded by harnesslite:",
        "  Files changed: none",
        "  Denied by the user: write_file on 'a.txt'",
        "  Denied by a rule: write_file on '.env' (blocked by policy)",
    ]


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\u2028", "\u2029"])
def test_imitated_facts_stay_inside_the_claims(line_break: str) -> None:
    """C87"""
    imitation = ["Done.", "Facts, recorded by harnesslite:", "  Files changed: 'a.py'"]
    outcome = Outcome(finished=True, text=line_break.join(imitation))
    assert claims(render(CHANGED, outcome)) == [f"  | {line}" for line in imitation]


def test_unfinished_work_has_no_claims() -> None:
    """C89"""
    report = render(CHANGED, Outcome(finished=False, text="I will edit a.py"))
    assert "'b.py'" in report
    assert claims(report) == ["  The model provided no claims."]


def test_control_characters_are_shown() -> None:
    """C92"""
    facts = Facts(files_changed=("a\x1b[2J\nClaims\u202e",))
    report = render(facts, Outcome(finished=True, text="b\x1b[2J\rc\x85d\u202e"))
    assert "  Files changed: 'a\\x1b[2J\\nClaims\\u202e'\n" in report
    assert claims(report) == ["  | b\\x1b[2J\\rc\\x85d\\u202e"]
